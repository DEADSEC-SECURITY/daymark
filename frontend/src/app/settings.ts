import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { PreviewStore } from './preview-store';
import { PageTitle } from './ui';
import GeneralSettings from './general-settings';

@Component({
  selector: 'daymark-settings',
  imports: [GeneralSettings, PageTitle, RouterLink, RouterLinkActive, RouterOutlet],
  template: `
    <daymark-page-title title="Settings" [context]="store.profile().name + ' · Finance profile'" />
    @if (store.isOwner()) {
      <nav class="settings-nav" aria-label="Settings sections">
        @for (section of sections; track section.path) {
          <a [routerLink]="section.path" routerLinkActive="active" ariaCurrentWhenActive="page">{{ section.label }}</a>
        }
      </nav>
      <router-outlet />
    } @else {
      <!-- A shared profile has no sections to manage, so a viewer sees only their own choices. -->
      <div class="settings-stack settings-narrow">
        <p class="status-note">This profile is shared with you for viewing. Its owner manages categories, data, and notifications.</p>
        <daymark-general-settings />
      </div>
    }
  `,
})
export default class Settings {
  readonly store = inject(PreviewStore);
  readonly sections = [
    {path: 'general', label: 'General'}, {path: 'categories', label: 'Categories'}, {path: 'data', label: 'Data'},
    {path: 'taxes', label: 'Taxes'}, {path: 'notifications', label: 'Notifications'},
    {path: 'ai', label: 'AI'}, {path: 'api', label: 'API'}, {path: 'mcp', label: 'MCP'},
  ];
}
