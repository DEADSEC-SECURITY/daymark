import { Component, computed, input } from '@angular/core';
import { categoryIcon, type CategoryAppearance } from './category-icons';
import { Icon } from './icon';

@Component({
  selector: 'daymark-category-symbol',
  imports: [Icon],
  host: {'aria-hidden': 'true'},
  template: `<svg [lucideIcon]="option().icon" [attr.data-category-icon]="option().key" [size]="size()"></svg>`,
  styles: `
    :host { display: inline-flex; flex: none; align-items: center; justify-content: center;
      color: var(--category-icon-color, var(--muted)); line-height: 1; }
    svg { display: block; }
  `,
})
export class CategorySymbol {
  readonly category = input<CategoryAppearance | null>();
  readonly size = input(16);
  readonly option = computed(() => categoryIcon(this.category()));
}
