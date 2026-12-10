import { Component, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { SwPush } from '@angular/service-worker';
import { FormSwitch } from './form-switch';
import { PreviewStore } from './preview-store';
import { WorkflowResource, dayLabel, errorText } from './workflow-tools';

interface NotificationSettings {
  digest: boolean;
  alerts: boolean;
  emailAvailable: boolean;
  emailVerificationUrl?: string | null;
  items: {id: string; label: string; title: string; due: string | null; path: string; urgent: boolean}[];
}
interface PushSettings {publicKey: string | null; active: boolean}

@Component({
  selector: 'daymark-notification-settings',
  imports: [FormSwitch, RouterLink],
  template: `
    @if (!store.live) { <p class="status-note" role="status">Notifications are available in a connected Daymark installation.</p> }
    @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
    @if (resource.status()) { <p class="status-note" role="status">{{ resource.status() }}</p> }
    @if (resource.loading()) { <p class="secondary" role="status">Loading notifications…</p> }
    @if (resource.data(); as data) {
      <div class="settings-stack settings-narrow">
        <section class="panel settings-card" aria-labelledby="notify-email">
          <header class="panel-heading settings-heading">
            <div><h2 id="notify-email">Email</h2>
              <p class="secondary">{{ data.emailAvailable
                ? 'Sign-in alerts and enabled reminders go to the verified email on your account.'
                : 'Email delivery needs a verified sign-in address and a configured mail service.' }}</p>
              @if (data.emailVerificationUrl) {
                <p><a class="text-action" [href]="data.emailVerificationUrl">Verify your account email</a></p>
              }</div>
          </header>
          <div class="settings-row settings-toggle">
            <span><strong id="weekly-digest">Weekly digest</strong>
              <small>Once a week, a count of everything in your reminders.</small></span>
            <button daymarkSwitch [checked]="data.digest" [disabled]="resource.saving() || (!data.emailAvailable && !data.digest)"
              aria-labelledby="weekly-digest" (click)="save(!data.digest, data.alerts)"></button>
          </div>
          <div class="settings-row settings-toggle">
            <span><strong id="email-alerts">Time-sensitive alerts</strong>
              <small>When something new needs your attention within a week.</small></span>
            <button daymarkSwitch [checked]="data.alerts" [disabled]="resource.saving() || (!data.emailAvailable && !data.alerts)"
              aria-labelledby="email-alerts" (click)="save(data.digest, !data.alerts)"></button>
          </div>
        </section>
        @if (browserPush.isEnabled && pushSettings()?.publicKey) {
          <section class="panel settings-card" aria-labelledby="notify-browser">
            <header class="panel-heading settings-heading"><h2 id="notify-browser">This device</h2></header>
            <div class="settings-row settings-toggle">
              <span><strong id="browser-alerts">Browser notifications</strong>
                <small>Show Daymark reminders on this device.</small></span>
              <button daymarkSwitch [checked]="!!pushSettings()?.active" [disabled]="changingPush()"
                aria-labelledby="browser-alerts" (click)="togglePush()"></button>
            </div>
            @if (pushError()) { <p class="form-error" role="alert">{{ pushError() }}</p> }
          </section>
        }
        <section class="panel settings-card" aria-labelledby="notify-reminders">
          <header class="panel-heading settings-heading">
            <div><h2 id="notify-reminders">Reminders</h2>
              <p class="secondary">What Daymark would tell you about today.</p></div>
          </header>
          <ul class="recurring-series">
            @for (row of data.items; track row.id) {
              <li>
                <span class="account-name"><strong>{{ row.title }}</strong>
                  <small>{{ row.label }}@if (row.due) { · {{ day(row.due) }} }</small></span>
                <a class="text-action" [routerLink]="row.path">View</a>
              </li>
            } @empty { <li class="empty">You’re all caught up.</li> }
          </ul>
        </section>
      </div>
    }
  `,
})
export default class NotificationSettingsPage {
  readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<NotificationSettings>(this.store, () => '/notifications');
  readonly day = dayLabel;
  readonly browserPush = inject(SwPush);
  readonly pushSettings = signal<PushSettings | null>(null);
  readonly pushError = signal('');
  readonly changingPush = signal(false);
  private readonly subscription = toSignal(this.browserPush.subscription, {initialValue: null});

  constructor() {
    effect(() => {
      if (this.store.activeId() && this.store.isOwner()) untracked(() => void this.resource.load());
    });
    effect(() => {
      const profile = this.store.activeId();
      const subscription = this.subscription();
      if (profile && this.store.isOwner() && this.browserPush.isEnabled) {
        untracked(() => void this.readPush(profile, subscription));
      }
    });
  }

  save(digest: boolean, alerts: boolean) {
    return this.resource.save('PUT', '/notifications', {digest, alerts}, 'Notification preferences saved.');
  }

  async togglePush(): Promise<void> {
    const profile = this.store.activeId();
    const settings = this.pushSettings();
    if (!settings?.publicKey || this.changingPush()) return;
    this.changingPush.set(true);
    this.pushError.set('');
    let subscription = this.subscription();
    try {
      if (settings.active && subscription) {
        await this.store.api.profile(profile, 'DELETE', '/push', {endpoint: subscription.endpoint});
        await this.browserPush.unsubscribe();
        subscription = null;
      } else {
        subscription ??= await this.browserPush.requestSubscription({serverPublicKey: settings.publicKey});
        await this.store.api.profile(profile, 'PUT', '/push', subscription.toJSON());
      }
    } catch (error) {
      this.pushError.set(errorText(error));
    } finally {
      await this.readPush(profile, subscription);
      this.changingPush.set(false);
    }
  }

  private async readPush(profile: string, subscription: PushSubscription | null): Promise<void> {
    try {
      const endpointHash = subscription ? new Uint8Array(await crypto.subtle.digest(
        'SHA-256', new TextEncoder().encode(subscription.endpoint))) : [];
      const hex = Array.from(endpointHash, byte => byte.toString(16).padStart(2, '0')).join('');
      const settings = await this.store.api.profile<PushSettings>(profile, 'GET', '/push?device=' + hex);
      if (this.store.activeId() === profile && this.subscription()?.endpoint === subscription?.endpoint) {
        this.pushSettings.set(settings);
      }
    } catch {
      if (this.store.activeId() === profile) this.pushSettings.set(null);
    }
  }
}
