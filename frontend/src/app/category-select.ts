import {
  Component, DestroyRef, ElementRef, HostListener, ViewEncapsulation, afterRenderEffect, computed, inject, input, model,
  signal, untracked, viewChild,
} from '@angular/core';
import { CategorySymbol } from './category-symbol';
import { normalizeMatch, type Category } from './finance';
import { Icon, type IconName } from './icon';
import { PreviewStore } from './preview-store';

/** A fixed entry listed ahead of the categories, such as "Uncategorized" or "All categories". */
export interface CategoryChoice { value: string; label: string; icon?: IconName }

interface Option {
  id: string;
  value: string;
  label: string;
  /** The group a category belongs to, shown beside its name on the closed control. */
  context: string;
  category: Category | null;
  icon: IconName | null;
  /** A group that can itself be chosen; its categories are listed beneath it. */
  heading: boolean;
  nested: boolean;
  disabled: boolean;
  keywords: string;
}
interface Section { key: string; title: string; options: Option[] }

let instances = 0;

/**
 * Category picker: a field-sized button that opens a searchable list grouped the way Settings groups categories.
 * Read the choice from `value`; give `name` to include it in a native form's data.
 */
@Component({
  selector: 'daymark-category-select',
  imports: [CategorySymbol, Icon],
  encapsulation: ViewEncapsulation.None,
  template: `
    @let chosen = current();
    <button #trigger type="button" class="category-trigger" [class.unset]="!chosen" [disabled]="disabled()"
      [attr.popovertarget]="panelId" aria-haspopup="listbox" [attr.aria-expanded]="open()"
      [attr.aria-label]="label() + ': ' + (chosen ? chosen.label + (chosen.context ? ', ' + chosen.context : '') : placeholder())"
      (keydown)="triggerKey($event)">
      @if (chosen) {
        <span class="category-tile">
          @if (chosen.icon) { <svg [lucideIcon]="chosen.icon" [size]="15" aria-hidden="true"></svg> }
          @else { <daymark-category-symbol [category]="chosen.category" [size]="15" /> }
        </span>
      }
      <span class="category-trigger-text">
        <span>{{ chosen ? chosen.label : placeholder() }}</span>
        @if (chosen?.context) { <small>{{ chosen!.context }}</small> }
      </span>
      <svg class="category-chevron" lucideIcon="chevron-down" aria-hidden="true"></svg>
    </button>
    @if (name()) { <input type="hidden" [attr.name]="name()" [value]="value()"> }
    <div #panel class="category-panel" popover="auto" [id]="panelId" (beforetoggle)="beforeToggle($event)"
      (toggle)="toggled($event)" (keydown)="panelKey($event)" (click)="panelClick($event)">
      @if (open()) {
        <header class="category-panel-head">
          <strong>{{ label() }}</strong>
          <button type="button" class="icon-button" aria-label="Close" (click)="close()"><svg lucideIcon="x"></svg></button>
        </header>
        <div class="category-search">
          <svg lucideIcon="search" aria-hidden="true"></svg>
          <input #search type="search" role="combobox" aria-label="Search categories" aria-autocomplete="list"
            aria-expanded="true" [attr.aria-controls]="listId" [attr.aria-activedescendant]="active()?.id ?? null"
            placeholder="Search categories" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="80"
            [value]="query()" (input)="filter(search.value)">
        </div>
        <div #list class="category-options" role="listbox" tabindex="-1" [id]="listId" [attr.aria-label]="label()">
          @for (section of visible(); track section.key) {
            <div class="category-section" role="group" [attr.aria-label]="section.title || null">
              @if (section.title && !section.options[0].heading) { <p class="category-heading" aria-hidden="true">{{ section.title }}</p> }
              @for (option of section.options; track option.id) {
                <div class="category-option" role="option" [id]="option.id" [class.active]="option.id === active()?.id"
                  [class.heading]="option.heading" [class.nested]="option.nested"
                  [attr.aria-selected]="option.value === value()" [attr.aria-disabled]="option.disabled || null"
                  (click)="choose(option)" (pointermove)="activeId.set(option.id)">
                  <span class="category-tile">
                    @if (option.icon) { <svg [lucideIcon]="option.icon" [size]="17" aria-hidden="true"></svg> }
                    @else { <daymark-category-symbol [category]="option.category" [size]="17" /> }
                  </span>
                  <span class="category-option-name">{{ option.label }}</span>
                  @if (option.value === value()) { <svg class="category-check" lucideIcon="check" aria-hidden="true"></svg> }
                </div>
              }
            </div>
          } @empty {
            <p class="category-empty">No categories match “{{ query().trim() }}”.</p>
          }
        </div>
      }
    </div>
  `,
  styles: `
    daymark-category-select { display: block; min-inline-size: 0; max-inline-size: 100%; }

    .category-trigger {
      display: flex;
      align-items: center;
      gap: 9px;
      inline-size: 100%;
      min-inline-size: 0;
      min-block-size: var(--field-height);
      padding: 5px 10px 5px 8px;
      border: 1px solid var(--strong-line);
      border-radius: var(--control-radius);
      background: var(--panel);
      color: var(--ink);
      font-size: var(--field-font-size, 1rem);
      font-weight: var(--field-font-weight, 450);
      text-align: start;
    }
    .category-trigger.unset { padding-inline-start: 12px; color: var(--muted); }
    .category-trigger:where(:not(:disabled)):hover { border-color: var(--muted); }
    .category-trigger[aria-expanded="true"] { border-color: var(--teal); box-shadow: 0 0 0 2px var(--teal-soft); }
    .category-trigger:disabled { background: var(--background); color: var(--muted); opacity: 1; }

    .category-tile {
      flex: none;
      display: grid;
      place-items: center;
      inline-size: 26px;
      block-size: 26px;
      border-radius: 7px;
      background: var(--teal-soft);
      color: var(--teal-dark);
      --category-icon-color: var(--teal-dark);
    }
    .category-trigger-text { flex: 1 1 auto; display: flex; align-items: baseline; gap: 7px; min-inline-size: 0; }
    .category-trigger-text > span { flex: 0 1 auto; min-inline-size: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    .category-trigger-text > small {
      flex: 1 1 0; min-inline-size: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
      font-size: .82em; font-weight: 450;
    }
    .category-chevron { inline-size: 16px; block-size: 16px; color: var(--muted); }
    .category-trigger[aria-expanded="true"] .category-chevron { transform: rotate(180deg); }

    /* A chip-sized control for a value shown inline, such as a row of transaction facts. */
    daymark-category-select.compact { display: inline-block; }
    daymark-category-select.compact .category-trigger { inline-size: auto; max-inline-size: 100%; min-block-size: 36px; padding-block: 4px; }
    daymark-category-select.compact .category-tile { inline-size: 24px; block-size: 24px; }
    daymark-category-select.compact .category-trigger-text > small { flex: 0 1 auto; }

    .category-panel {
      position: fixed;
      inset: auto;
      margin: 0;
      padding: 0;
      overflow: hidden;
      flex-direction: column;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: var(--panel);
      color: var(--ink);
      box-shadow: 0 12px 34px #1925202b, 0 2px 6px #19252012;
      font-size: .93rem;
      font-weight: 450;
      line-height: 1.3;
      letter-spacing: 0;
      text-align: start;
      text-transform: none;
      white-space: normal;
      cursor: default;
    }
    .category-panel:popover-open { display: flex; }
    /* The panel sits inside whatever form or list holds the control, so its parts state their own layout. */
    .category-panel :is(.category-options, .category-section) { display: block; min-block-size: 0; margin: 0; padding: 0; border: 0; }
    .category-panel .category-panel-head { display: none; }

    .category-panel .category-search { flex: none; position: relative; display: flex; align-items: center; min-block-size: 0; margin: 0; padding: 8px; border: 0; border-block-end: 1px solid var(--line); }
    .category-search > svg { position: absolute; inset-inline-start: 19px; inline-size: 17px; block-size: 17px; color: var(--muted); pointer-events: none; }
    .category-search > input {
      min-block-size: 38px; padding-block: 6px; padding-inline-start: 36px;
      border-color: transparent; background: var(--background); font-size: .93rem; font-weight: 450;
    }
    .category-search > input:focus-visible { outline-offset: -1px; }

    .category-panel .category-options { flex: 1 1 auto; overflow-y: auto; overscroll-behavior: contain; padding: 0 6px 6px; scroll-padding-block: 34px 6px; }
    .category-options:focus-visible { outline: none; }
    .category-panel .category-section:first-child:not(:has(> .category-heading)) { padding-block-start: 6px; }
    .category-heading {
      position: sticky; inset-block-start: 0; z-index: 1; margin: 0; padding: 11px 8px 5px;
      background: var(--panel); color: var(--muted); font-size: .74rem; font-weight: 640; letter-spacing: .03em; text-transform: uppercase;
    }
    .category-panel .category-option {
      display: flex; align-items: center; justify-content: flex-start; gap: 10px; min-block-size: 40px; margin: 0; padding: 5px 8px;
      border: 0; border-radius: 8px; cursor: pointer; overflow-wrap: anywhere;
    }
    .category-option .category-tile { inline-size: 28px; block-size: 28px; background: transparent; color: var(--muted); --category-icon-color: var(--muted); }
    .category-option.active { background: var(--control-hover); }
    .category-option[aria-selected="true"] { font-weight: 620; }
    .category-option[aria-selected="true"] .category-tile { background: var(--teal-soft); color: var(--teal-dark); --category-icon-color: var(--teal-dark); }
    .category-option[aria-disabled="true"] { color: var(--muted); cursor: not-allowed; opacity: .55; }
    .category-panel .category-option.heading { margin-block-start: 6px; font-weight: 620; }
    .category-panel .category-option.nested { padding-inline-start: 22px; }
    .category-option-name { flex: 1 1 auto; min-inline-size: 0; }
    .category-check { inline-size: 16px; block-size: 16px; color: var(--teal-dark); }
    .category-empty { margin: 0; padding: 22px 12px; color: var(--muted); text-align: center; }

    @media (prefers-reduced-motion: no-preference) {
      .category-panel { transition: opacity .12s ease-out, translate .12s ease-out; }
      @starting-style { .category-panel:popover-open { opacity: 0; translate: 0 -4px; } }
    }

    /* On a phone the list opens as a sheet from the bottom edge, above the on-screen keyboard. */
    @media (max-width: 600px) {
      .category-panel {
        inset: auto 0 var(--category-keyboard, 0px) 0;
        inline-size: 100%;
        max-inline-size: none;
        max-block-size: min(78dvh, calc(100dvh - var(--category-keyboard, 0px) - 24px));
        border-inline: 0;
        border-block-end: 0;
        border-radius: 16px 16px 0 0;
        padding-block-end: env(safe-area-inset-bottom);
        font-size: 1rem;
      }
      .category-panel::backdrop { background: #12222566; }
      .category-panel .category-panel-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 8px 0 16px; }
      .category-panel-head .icon-button { min-inline-size: 44px; min-block-size: 44px; }
      .category-search > input { min-block-size: 44px; font-size: 1rem; }
      .category-panel .category-option { min-block-size: 48px; }
      @starting-style { .category-panel:popover-open { opacity: 1; translate: 0 24px; } }
    }

    @media (forced-colors: active) {
      .category-option.active { outline: 2px solid Highlight; outline-offset: -2px; }
    }
  `,
})
export class CategorySelect {
  private readonly store = inject(PreviewStore);
  private readonly trigger = viewChild.required<ElementRef<HTMLButtonElement>>('trigger');
  private readonly panel = viewChild.required<ElementRef<HTMLDivElement>>('panel');
  private readonly search = viewChild<ElementRef<HTMLInputElement>>('search');
  private readonly list = viewChild<ElementRef<HTMLDivElement>>('list');
  private readonly uid = 'category-select-' + ++instances;
  readonly panelId = this.uid + '-panel';
  readonly listId = this.uid + '-list';

  /** The chosen category id, or the value of one of the fixed `choices`. */
  readonly value = model('');
  /** Names the control for assistive technology and titles the sheet on a phone. */
  readonly label = input('Category');
  readonly placeholder = input('Choose category');
  /** Categories to offer. Defaults to every category a transaction can be assigned. */
  readonly categories = input<readonly Category[]>();
  /** Offer groups as choices too, with their categories listed beneath them. */
  readonly groups = input(false);
  readonly choices = input<readonly CategoryChoice[]>([]);
  /** Category ids that are listed but can't be chosen, such as ones already used elsewhere in the form. */
  readonly unavailable = input<readonly string[]>([]);
  readonly disabled = input(false);
  /** Submits the value with the surrounding native form under this name. */
  readonly name = input('');

  readonly open = signal(false);
  readonly query = signal('');
  private opening = false;
  readonly activeId = signal('');
  private readonly shown = signal(false);
  private readonly reveal = signal(0);

  private readonly sections = computed<Section[]>(() => {
    const all = this.store.profile().categories;
    const offered = this.categories() ?? this.store.categoryChoices();
    const unavailable = new Set(this.unavailable());
    const withGroups = this.groups();
    let count = 0;
    const option = (value: string, label: string, extra: Partial<Option>): Option => ({
      id: this.uid + '-option-' + count++, value, label, context: '', category: null, icon: null, heading: false,
      nested: false, disabled: unavailable.has(value), keywords: normalizeMatch(label), ...extra,
    });
    const sections = new Map<string, Section>();
    const section = (key: string, title: string): Section => {
      let entry = sections.get(key);
      if (!entry) sections.set(key, entry = {key, title, options: []});
      return entry;
    };
    const fixed = this.choices();
    if (fixed.length) section('@choices', '').options = fixed.map(choice => option(choice.value, choice.label, {icon: choice.icon ?? null}));
    for (const category of offered) {
      if (category.group) {
        if (withGroups) section(category.id, category.name).options.unshift(option(category.id, category.name, {category, heading: true}));
        continue;
      }
      const parent = category.parentId ? all.find(entry => entry.id === category.parentId) : undefined;
      section(parent?.id ?? '@loose', parent?.name ?? '').options.push(option(category.id, category.name, {
        category, context: parent?.name ?? '', nested: withGroups && !!parent,
        keywords: normalizeMatch(category.name + ' ' + (parent?.name ?? '')),
      }));
    }
    return [...sections.values()].filter(entry => entry.options.length);
  });

  /** What the closed control shows: the matching entry, or the category itself when it isn't one of those offered. */
  readonly current = computed<Pick<Option, 'label' | 'context' | 'category' | 'icon'> | null>(() => {
    const value = this.value();
    for (const section of this.sections()) {
      const match = section.options.find(option => option.value === value);
      if (match) return match;
    }
    const categories = this.store.profile().categories;
    const category = value ? categories.find(entry => entry.id === value) : undefined;
    return category ? {label: category.name, category, icon: null,
      context: categories.find(entry => entry.id === category.parentId)?.name ?? ''} : null;
  });

  readonly visible = computed<Section[]>(() => {
    const terms = normalizeMatch(this.query()).split(' ').filter(Boolean);
    if (!terms.length) return this.sections();
    return this.sections().map(section => ({...section,
      options: section.options.filter(option => terms.every(term => option.keywords.includes(term)))}))
      .filter(section => section.options.length);
  });
  private readonly selectable = computed(() => this.visible().flatMap(section => section.options).filter(option => !option.disabled));
  readonly active = computed(() => {
    const options = this.selectable();
    const chosen = options.find(option => option.id === this.activeId());
    if (chosen) return chosen;
    // While searching, a name that starts with the text beats one that only contains it ("rest" → Restaurants, not Interest).
    const text = normalizeMatch(this.query());
    return (text && options.find(option => (' ' + option.keywords).includes(' ' + text))) || options[0] || null;
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => this.unwatch());
    // The list is rendered after the panel opens, so focus and the first scroll wait for that render.
    afterRenderEffect(() => {
      if (!this.shown()) return;
      const field = this.search()?.nativeElement;
      if (matchMedia('(hover: hover) and (pointer: fine)').matches) field?.focus();
      else this.list()?.nativeElement.focus();
    });
    afterRenderEffect(() => {
      this.reveal();
      const id = untracked(() => this.active()?.id);
      if (!id || !untracked(() => this.open())) return;
      // Opening shows the current choice with its neighbours around it; moving through the list scrolls only as far as needed.
      document.getElementById(id)?.scrollIntoView({block: this.opening ? 'center' : 'nearest'});
      this.opening = false;
    });
  }

  beforeToggle(event: Event): void {
    if ((event as ToggleEvent).newState !== 'open') return;
    this.query.set('');
    this.activeId.set(this.sections().flatMap(section => section.options).find(option => option.value === this.value())?.id ?? '');
    this.open.set(true);
    this.opening = true;
    this.position();
    this.reveal.update(count => count + 1);
  }

  toggled(event: Event): void {
    const open = (event as ToggleEvent).newState === 'open';
    this.shown.set(open);
    if (open) {
      this.position();
      window.addEventListener('scroll', this.onScroll, {capture: true, passive: true});
      window.visualViewport?.addEventListener('resize', this.onViewport);
    } else {
      this.unwatch();
      this.open.set(false);
      this.query.set('');
    }
  }

  triggerKey(event: KeyboardEvent): void {
    if (this.open() || event.ctrlKey || event.metaKey || event.altKey) return;
    const typed = event.key.length === 1 && event.key !== ' ';
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' && !typed) return;
    event.preventDefault();
    this.panel().nativeElement.showPopover();
    if (typed) this.filter(event.key);
  }

  filter(text: string): void {
    this.query.set(text);
    this.activeId.set('');
    this.reveal.update(count => count + 1);
  }

  panelKey(event: KeyboardEvent): void {
    const options = this.selectable();
    const index = options.indexOf(this.active()!);
    let next: number;
    switch (event.key) {
      case 'Escape':
        event.preventDefault();
        event.stopPropagation();
        this.close();
        return;
      case 'Tab': this.close(); return;
      case 'Enter': {
        // Enter in the search field must never submit the surrounding form.
        event.preventDefault();
        const active = this.active();
        if (active) this.choose(active);
        return;
      }
      case 'ArrowDown': next = index + 1 < options.length ? index + 1 : 0; break;
      case 'ArrowUp': next = index > 0 ? index - 1 : options.length - 1; break;
      case 'PageDown': next = Math.min(options.length - 1, index + 8); break;
      case 'PageUp': next = Math.max(0, index - 8); break;
      default: return;
    }
    event.preventDefault();
    if (!options.length) return;
    this.activeId.set(options[next].id);
    this.reveal.update(count => count + 1);
  }

  panelClick(event: MouseEvent): void {
    // Inside a <label>, an unhandled click would be forwarded to the trigger and reopen the list.
    // The search field is left alone so its own clear button keeps working.
    if (!(event.target instanceof HTMLInputElement)) event.preventDefault();
    const panel = this.panel().nativeElement;
    if (event.target !== panel) return;
    const box = panel.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) this.close();
  }

  choose(option: Option): void {
    if (option.disabled) return;
    this.close();
    if (option.value !== this.value()) this.value.set(option.value);
  }

  close(): void {
    const panel = this.panel().nativeElement;
    if (panel.matches(':popover-open')) panel.hidePopover();
    this.trigger().nativeElement.focus();
  }

  @HostListener('window:resize')
  position(): void {
    if (!this.open()) return;
    const panel = this.panel().nativeElement;
    const anchor = this.trigger().nativeElement.getBoundingClientRect();
    if (anchor.height === 0) {
      if (panel.matches(':popover-open')) panel.hidePopover();
      return;
    }
    const style = panel.style;
    const viewportHeight = window.innerHeight;
    if (matchMedia('(max-width: 600px)').matches) {
      for (const property of ['left', 'top', 'bottom', 'width', 'max-height']) style.removeProperty(property);
      const view = window.visualViewport;
      style.setProperty('--category-keyboard', (view ? Math.max(0, viewportHeight - view.height - view.offsetTop) : 0) + 'px');
      return;
    }
    const inset = 10;
    const gap = 6;
    const viewportWidth = document.documentElement.clientWidth;
    const width = Math.min(Math.max(anchor.width, 300), 440, viewportWidth - inset * 2);
    // The list starts where a wider control starts. Under a narrower one it grows toward the middle of the window.
    const left = anchor.width < width && anchor.left + anchor.width / 2 > viewportWidth / 2 ? anchor.right - width : anchor.left;
    const below = viewportHeight - anchor.bottom - gap - inset;
    const above = anchor.top - gap - inset;
    const openAbove = below < 300 && above > below;
    style.width = width + 'px';
    style.left = Math.max(inset, Math.min(left, viewportWidth - width - inset)) + 'px';
    style.top = openAbove ? 'auto' : anchor.bottom + gap + 'px';
    style.bottom = openAbove ? viewportHeight - anchor.top + gap + 'px' : 'auto';
    style.maxHeight = Math.max(120, Math.min(440, openAbove ? above : below)) + 'px';
  }

  private readonly onScroll = (event: Event): void => {
    const target = event.target;
    if (!(target instanceof Node) || !this.panel().nativeElement.contains(target)) this.position();
  };

  private readonly onViewport = (): void => this.position();

  private unwatch(): void {
    window.removeEventListener('scroll', this.onScroll, true);
    window.visualViewport?.removeEventListener('resize', this.onViewport);
  }
}
