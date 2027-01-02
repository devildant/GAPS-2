import { of, Subject, throwError } from 'rxjs';
import { ScheduleSettingsComponent } from './schedule-settings.component';

describe('Schedule settings server selection', () => {
  const route = { snapshot: { queryParamMap: { get: () => null } } } as any;
  const audio = { overview: () => of({ profiles: [] }) } as any;

  it('selects a linked profile, preserves its zone and only sends its schedule', () => {
    const profile = { id: 'B', schedule: { hour: 20, minute: 15, day: 'fri', preset: 'weekly', zone: 'Europe/Paris' } };
    const api = {
      overview: () => of({ profiles: [{ id: 'A', schedule: null }, profile] }),
      saveSchedule: jasmine.createSpy().and.returnValues(throwError(() => ({})), of({ schedule: null })),
    };
    const component = new ScheduleSettingsComponent(
      { getSchedule: () => of({ movie: {}, tv: {}, presets: {}, days: {} }) } as any,
      { getActive: () => of({ source: 'emby', server: 'Demo', libraries: [] }) } as any, api as any,
      { snapshot: { queryParamMap: { get: () => 'B' } } } as any);
    component.ngOnInit();
    expect(component.activeTab).toBe('schedules');
    component.setAudioPreset('daily');
    component.saveAudio();
    expect(api.saveSchedule).toHaveBeenCalledWith('emby', 'B', { ...profile.schedule, preset: 'daily' });
    expect(component.audioError).toBeTruthy();
    expect(profile.schedule.preset).toBe('weekly');
    component.saveAudio(true);
    expect(component.audioProfile?.schedule).toBeNull();
    expect(api.saveSchedule).toHaveBeenCalledWith('emby', 'B', null);
    expect(component.audioError).toBe('');
  });
  it('saves the selected wall-clock time with the machine timezone for movies and TV', () => {
    const config = { movie: {}, tv: {}, presets: {}, days: {} };
    const service = { setSchedule: jasmine.createSpy().and.returnValue(of(config)) };
    const component = new ScheduleSettingsComponent(service as any, {} as any, audio, route);
    component.forms.movie.preset = 'monthly';
    component.forms.movie.libraries = ['Movies'];
    component.forms.movie.time = '04:15';
    component.forms.tv.preset = 'monthly';
    component.forms.tv.libraries = ['TV'];
    component.forms.tv.time = '05:30';
    component.save('movie');
    component.save('tv');
    expect(service.setSchedule.calls.argsFor(0)[0]).toEqual(jasmine.objectContaining({
      mediaType: 'movie', hour: 4, minute: 15, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    }));
    expect(service.setSchedule.calls.argsFor(1)[0]).toEqual(jasmine.objectContaining({
      mediaType: 'tv', hour: 5, minute: 30, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    }));
  });

  it('shows existing runs from another timezone in local time without changing the saved schedule', () => {
    const next = new Date('2026-10-05T01:15:00Z');
    const local = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const zone = local === 'Pacific/Kiritimati' ? 'America/New_York' : 'Pacific/Kiritimati';
    const block = { enabled: true, preset: 'weekly', hour: 15, minute: 15, dayOfWeek: 'mon', timezone: zone, next_run: next.toISOString() };
    const config = { movie: block, tv: block, presets: {}, days: {} };
    const service = { getSchedule: () => of(config), setSchedule: jasmine.createSpy() };
    const component = new ScheduleSettingsComponent(service as any, { getActive: () => of(null) } as any, audio, route);
    component.ngOnInit();
    const time = `${String(next.getHours()).padStart(2, '0')}:${String(next.getMinutes()).padStart(2, '0')}`;
    expect(component.forms.movie.time).toBe(time);
    expect(component.forms.tv.time).toBe(time);
    expect(component.forms.movie.dayOfWeek).toBe(['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'][next.getDay()]);
    expect(component.usesDifferentTimeZone(component.schedule?.movie)).toBeTrue();
    expect(service.setSchedule).not.toHaveBeenCalled();
    expect(block.hour).toBe(15);
  });

  it('uses the server whose libraries are shown, regardless of config response order', () => {
    const saved = new Subject<any>();
    const schedule = { getSchedule: () => saved };
    const active = { getActive: () => of({ source: 'jellyfin', server: 'New server', libraries: [] }) };
    const component = new ScheduleSettingsComponent(schedule as any, active as any, audio, route);
    component.ngOnInit();
    saved.next({ source: 'plex', movie: {}, tv: {}, presets: {}, days: {} });
    expect(component.activeSource).toBe('jellyfin');
    expect(component.activeServerName).toBe('New server');
  });

  for (const operation of ['save', 'disable'] as const) {
    for (const type of ['movie', 'tv'] as const) {
      it(`preserves the other schedule's unsaved edits when ${operation} completes for ${type}`, () => {
        const config = { movie: {}, tv: {}, presets: {}, days: {} };
        const schedule = { setSchedule: () => of(config), disableSchedule: () => of(config) };
        const component = new ScheduleSettingsComponent(schedule as any, {} as any, audio, route);
        component.forms.movie.preset = 'weekly';
        component.forms.movie.libraries = ['Movies'];
        component.forms.movie.time = '19:30';
        component.forms.movie.dayOfWeek = 'fri';
        component.forms.tv.preset = 'daily';
        component.forms.tv.libraries = ['TV'];
        component.forms.tv.time = '21:45';
        component.forms.tv.dayOfWeek = 'sat';
        component[operation](type);
        if (type === 'movie') {
          expect(component.forms.tv.preset).toBe('daily');
          expect(component.forms.tv.libraries).toEqual(['TV']);
          expect(component.forms.tv.time).toBe('21:45');
          expect(component.forms.tv.dayOfWeek).toBe('sat');
        } else {
          expect(component.forms.movie.preset).toBe('weekly');
          expect(component.forms.movie.libraries).toEqual(['Movies']);
          expect(component.forms.movie.time).toBe('19:30');
          expect(component.forms.movie.dayOfWeek).toBe('fri');
        }
      });
    }
  }
  it('saving history retention preserves both unsaved schedule forms', () => {
    const service = { setHistoryLimit: jasmine.createSpy().and.returnValue(of({ historyLimit: 25, run_history: [] })) };
    const component = new ScheduleSettingsComponent(service as any, {} as any, audio, route);
    component.schedule = { historyLimit: 50, movie: {}, tv: {} } as any;
    component.forms.movie.preset = 'weekly';
    component.forms.movie.libraries = ['Unsaved movies'];
    component.forms.tv.time = '23:30';
    component.forms.tv.libraries = ['Unsaved TV'];
    component.saveHistoryLimit(25);
    expect(service.setHistoryLimit).toHaveBeenCalledWith(25);
    expect(component.schedule.historyLimit).toBe(25);
    expect(component.forms.movie.preset).toBe('weekly');
    expect(component.forms.movie.libraries).toEqual(['Unsaved movies']);
    expect(component.forms.tv.time).toBe('23:30');
    expect(component.forms.tv.libraries).toEqual(['Unsaved TV']);
    expect(component.savingHistory).toBeFalse();
  });

  it('keeps existing history visible and shows a retryable error when retention saving fails', () => {
    const service = { setHistoryLimit: () => throwError(() => ({ error: { error: 'Storage unavailable' } })) };
    const component = new ScheduleSettingsComponent(service as any, {} as any, audio, route);
    const before = { historyLimit: 50, run_history: [{ missing: 5 }] } as any;
    component.schedule = before;
    component.saveHistoryLimit(10);
    expect(component.schedule).toBe(before);
    expect(component.historyError).toBe('Storage unavailable');
    expect(component.savingHistory).toBeFalse();
  });

});
