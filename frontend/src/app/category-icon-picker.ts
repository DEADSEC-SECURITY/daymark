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
        @if (category().icon) {
          <button class="text-action" type="button" (click)="choose(null)">Use automatic icon</button>
        }
      </div>
      @if (expanded()) {
        <div id="category-icon-options" class="icon-picker-options">
          <label>
            <span class="sr-only">Search icons</span>
            <input #search type="search" placeholder="Search icons" [value]="query()" (input)="query.set(search.value)"
              (keydown.enter)="$event.preventDefault()">
          </label>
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
    .icon-picker legend { padding: 0; margin-bottom: 6px; }
    .icon-picker-control { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 14px; }
    .icon-picker-trigger { justify-content: flex-start; min-width: 160px; }
    .icon-picker-trigger > svg { margin-inline-start: auto; width: 16px; height: 16px; }
    .icon-picker-options { margin-top: 8px; padding: 10px; border: 1px solid var(--line); border-radius: 8px; }
    .icon-picker-options p { padding-top: 10px; }
    .icon-picker-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(40px, 1fr)); gap: 4px;
      max-height: 176px; overflow-y: auto; padding: 4px; margin-top: 6px; }
    .icon-picker-grid button { width: 100%; min-height: 40px; }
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
