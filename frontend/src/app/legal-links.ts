import { Component, DOCUMENT, inject, signal } from '@angular/core';

@Component({
  selector: 'daymark-legal-links',
  template: `
    <ul>
      @for (link of links; track link.path) {
        <li>
          <span>
            <a [href]="link.path" target="_blank" rel="noopener noreferrer">{{ link.label }}</a>
            <small>{{ url(link.path) }}</small>
          </span>
          <button type="button" class="button" (click)="copy(link.path, link.label)"
            [attr.aria-label]="'Copy ' + link.label.toLowerCase() + ' URL'">Copy link</button>
        </li>
      }
    </ul>
    @if (notice()) { <small class="secondary" role="status">{{ notice() }}</small> }
  `,
  styles: `
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px 12px; padding-block: 10px; }
    li + li { border-block-start: 1px solid var(--line); }
    li > span { flex: 1 1 220px; min-inline-size: 0; }
    small { display: block; color: var(--muted); overflow-wrap: anywhere; }
    a { text-decoration: underline; text-underline-offset: .15em; }
  `,
})
export class LegalLinks {
  private readonly document = inject(DOCUMENT);
  readonly notice = signal('');
  readonly links = [
    {path: '/privacy.html', label: 'Privacy policy'},
    {path: '/terms.html', label: 'Terms of service'},
  ];

  url(path: string): string { return new URL(path, this.document.location.origin).href; }

  async copy(path: string, label: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(this.url(path));
      this.notice.set(label + ' link copied.');
    } catch {
      this.notice.set('Select and copy the URL shown above.');
    }
  }
}
