import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { PreviewStore } from './preview-store';
import { PageTitle } from './ui';

@Component({
  selector: 'daymark-settings',
  imports: [PageTitle, RouterLink, RouterLinkActive, RouterOutlet],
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
      <section class="panel settings-panel"><p>This profile is shared with you for viewing.</p></section>
    }
  `,
})
export default class Settings {
  readonly store = inject(PreviewStore);
  readonly sections = [
    {path: 'categories', label: 'Categories'}, {path: 'data', label: 'Data'},
    {path: 'api', label: 'API'}, {path: 'mcp', label: 'MCP'},
  ];
}
