import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { AdminData } from './admin-data';
import { PageTitle } from './ui';

@Component({
  selector: 'daymark-admin-settings',
  imports: [PageTitle, RouterLink, RouterLinkActive, RouterOutlet],
  providers: [AdminData],
  styleUrl: './admin-settings.css',
  template: `
    <daymark-page-title title="Admin" context="Settings for everyone who signs in to this Daymark installation" />
    <nav class="settings-nav" aria-label="Admin sections">
      @for (section of sections; track section.path) {
        <a [routerLink]="section.path" routerLinkActive="active" ariaCurrentWhenActive="page">{{ section.label }}</a>
      }
    </nav>
    @if (data.settings()) {
      <router-outlet />
    } @else if (data.error()) {
      <section class="panel settings-card admin-card">
        <p class="form-error" role="alert">{{ data.error() }}</p>
        <div class="admin-actions"><button type="button" class="button" (click)="data.load()">Try again</button></div>
      </section>
    } @else {
      <p class="secondary" role="status">Loading admin settings…</p>
    }
  `,
})
export default class AdminSettingsPage {
  readonly data = inject(AdminData);
  readonly sections = [
    {path: 'api-keys', label: 'API keys'}, {path: 'bank-connections', label: 'Bank connections'},
    {path: 'ai-providers', label: 'AI providers'}, {path: 'ai-features', label: 'AI features'},
    {path: 'email', label: 'Email'}, {path: 'users', label: 'Users'},
  ];

  constructor() {
    void this.data.load();
  }
}
