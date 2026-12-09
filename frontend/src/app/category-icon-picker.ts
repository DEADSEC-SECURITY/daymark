import { Component, computed, ElementRef, input, output, signal, viewChild } from '@angular/core';
import { categoryIcon, filterCategoryIcons, type CategoryAppearance } from './category-icons';
import { CategorySymbol } from './category-symbol';
import { Icon } from './icon';

@Component({
  selector: 'daymark-category-icon-picker',
  imports: [CategorySymbol, Icon],
  template: `
    <fieldset class="icon-picker">
      <legend>Icon</legend>
      <div class="icon-picker-control">
        <button #trigger class="button icon-picker-trigger" type="button" [attr.aria-expanded]="expanded()"
          [attr.aria-controls]="expanded() ? 'category-icon-options' : null" (click)="toggle()">
          <daymark-category-symbol [category]="category()" [size]="20" />
          <span>{{ category().icon ? selected().label : 'Automatic' }}</span>
          <svg lucideIcon="chevron-down"></svg>
        </button>
      </div>
      @if (expanded()) {
        <div id="category-icon-options" class="icon-picker-options">
          <div class="icon-picker-tools">
            <label>
              <span class="sr-only">Search icons</span>
              <input #search type="search" placeholder="Search icons" [value]="query()" (input)="query.set(search.value)"
                (keydown.enter)="$event.preventDefault()">
            </label>
            @if (category().icon) {
              <button class="button" type="button" (click)="choose(null)">Use automatic icon</button>
            }
          </div>
          @if (choices().length) {
            <div class="icon-picker-grid" role="group" aria-label="Available category icons">
              @for (option of choices(); track option.key) {
                <button type="button" class="icon-button" [title]="option.label" [attr.aria-label]="option.label"
                  [attr.aria-pressed]="category().icon === option.key" (click)="choose(option.key)">
                  <svg [lucideIcon]="option.icon" [size]="20"></svg>
                </button>
              }
            </div>
          } @else {
            <p class="secondary">No icons match your search.</p>
          }
        </div>
      }
    </fieldset>
  `,
  styles: `
    .icon-picker { margin: 0; padding: 0; border: 0; min-width: 0; }
    .icon-picker legend { padding: 0; margin-bottom: 6px; font-size: .85rem; font-weight: 580; }
    .icon-picker-trigger { justify-content: flex-start; inline-size: 100%; min-block-size: var(--field-height); padding-inline: 8px 12px; font-weight: 450; }
    .icon-picker-trigger daymark-category-symbol { inline-size: 28px; block-size: 28px; border-radius: 8px; background: var(--teal-soft); --category-icon-color: var(--teal-dark); }
    .icon-picker-trigger[aria-expanded="true"] { border-color: var(--teal); box-shadow: 0 0 0 2px var(--teal-soft); }
    .icon-picker-trigger > svg { margin-inline-start: auto; width: 16px; height: 16px; color: var(--muted); }
    .icon-picker-options { display: grid; gap: 10px; margin-top: 8px; padding: 12px; border: 1px solid var(--line); border-radius: 10px; background: #fafbf8; }
    .icon-picker-tools { display: flex; flex-wrap: wrap; gap: 8px; }
    .icon-picker-tools label { flex: 1 1 160px; min-width: 0; }
    .icon-picker-tools .button { min-block-size: 44px; padding-inline: 12px; font-size: .88rem; }
    .icon-picker-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(44px, 1fr)); gap: 4px;
      max-height: 196px; overflow-y: auto; padding: 2px; }
    .icon-picker-grid button { width: 100%; min-height: 44px; border: 1px solid transparent; }
    .icon-picker-grid button[aria-pressed="true"] { background: var(--teal-soft); border-color: var(--teal); color: var(--teal-dark); }
  `,
})
export class CategoryIconPicker {
  readonly category = input.required<CategoryAppearance>();
  readonly picked = output<string | null>();
  readonly expanded = signal(false);
  readonly query = signal('');
  readonly selected = computed(() => categoryIcon(this.category()));
  readonly choices = computed(() => filterCategoryIcons(this.query()));
  private readonly trigger = viewChild.required<ElementRef<HTMLButtonElement>>('trigger');

  toggle(): void {
    this.expanded.update(open => !open);
    this.query.set('');
  }

  choose(icon: string | null): void {
    this.picked.emit(icon);
    this.expanded.set(false);
    this.trigger().nativeElement.focus();
  }
}
