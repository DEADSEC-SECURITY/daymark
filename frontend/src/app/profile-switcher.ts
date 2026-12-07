import { Component, DestroyRef, ElementRef, HostListener, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';

@Component({
  selector: 'daymark-profile-switcher',
  imports: [Icon, NgTemplateOutlet],
  templateUrl: './profile-switcher.html',
  styleUrl: './profile-switcher.css',
  host: { '[class.header-switcher]': 'placement() === "header"', '[class.compact-switcher]': 'compact()' },
})
export class ProfileSwitcher {
  private readonly store = inject(PreviewStore);
  private readonly trigger = viewChild<ElementRef<HTMLButtonElement>>('trigger');
  private readonly menu = viewChild<ElementRef<HTMLDivElement>>('menu');
  private initialFocus: 'first' | 'last' | 'active' = 'active';
  readonly placement = input<'sidebar' | 'header'>('sidebar');
  readonly compact = input(false);
  readonly selected = output<string>();
  readonly expanded = signal(false);
  readonly profiles = this.store.profileEntries;
  readonly activeId = this.store.activeId;
  readonly current = computed(() => this.profiles().find(profile => profile.id === this.activeId()));
  readonly menuId = computed(() => 'finance-profile-menu-' + this.placement());

  constructor() {
    inject(DestroyRef).onDestroy(() => window.removeEventListener('scroll', this.onScroll, true));
  }

  initials(name: string): string {
    const words = name.trim().split(/\s+/);
    return (words[0].charAt(0) + (words.length > 1 ? words.at(-1)!.charAt(0) : '')).toLocaleUpperCase();
  }

  triggerKey(event: KeyboardEvent): void {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    this.initialFocus = event.key === 'ArrowDown' ? 'first' : 'last';
    this.menu()?.nativeElement.showPopover();
  }

  beforeToggle(event: Event): void {
    if ((event as ToggleEvent).newState === 'open') this.positionMenu();
  }

  onToggle(event: Event): void {
    const open = (event as ToggleEvent).newState === 'open';
    this.expanded.set(open);
    if (!open) {
      window.removeEventListener('scroll', this.onScroll, true);
      return;
    }
    this.positionMenu();
    window.addEventListener('scroll', this.onScroll, { capture: true, passive: true });
    const options = this.options();
    const index = this.initialFocus === 'first' ? 0 : this.initialFocus === 'last' ? options.length - 1
      : this.profiles().findIndex(profile => profile.id === this.activeId());
    options[Math.max(0, index)]?.focus();
    this.initialFocus = 'active';
  }

  menuKey(event: KeyboardEvent): void {
    if (event.key === 'Escape' || event.key === 'Tab') {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
      }
      this.close();
      return;
    }
    const options = this.options();
    const currentIndex = options.indexOf(document.activeElement as HTMLButtonElement);
    let next: number;
    switch (event.key) {
      case 'ArrowDown': next = (currentIndex + 1) % options.length; break;
      case 'ArrowUp': next = (currentIndex + options.length - 1) % options.length; break;
      case 'Home': next = 0; break;
      case 'End': next = options.length - 1; break;
      default: return;
    }
    event.preventDefault();
    options[next]?.focus();
  }

  choose(id: string): void {
    this.close();
    if (id !== this.activeId()) this.selected.emit(id);
  }

  @HostListener('window:resize')
  positionMenu(): void {
    const button = this.trigger()?.nativeElement;
    const menu = this.menu()?.nativeElement;
    if (!button || !menu) return;
    const anchor = button.getBoundingClientRect();
    if (anchor.height === 0) {
      if (menu.matches(':popover-open')) menu.hidePopover();
      return;
    }
    const inset = 10;
    const gap = 8;
    const viewportWidth = document.documentElement.clientWidth;
    const viewportHeight = window.innerHeight;
    const width = Math.min(Math.max(anchor.width, 240), viewportWidth - inset * 2);
    const phone = this.placement() === 'header';
    const rail = this.compact() && !phone;
    const left = phone ? anchor.right - width : rail ? anchor.right + gap : anchor.left;
    const below = viewportHeight - anchor.bottom - gap - inset;
    const above = anchor.top - gap - inset;
    const openAbove = !rail && below < 230 && above > below;
    const top = rail ? Math.min(anchor.top, viewportHeight - 190) : anchor.bottom + gap;
    menu.style.width = width + 'px';
    menu.style.left = Math.max(inset, Math.min(left, viewportWidth - width - inset)) + 'px';
    menu.style.top = openAbove ? 'auto' : Math.max(inset, top) + 'px';
    menu.style.bottom = openAbove ? viewportHeight - anchor.top + gap + 'px' : 'auto';
    menu.style.maxHeight = Math.max(0, rail ? viewportHeight - Math.max(inset, top) - inset : openAbove ? above : below) + 'px';
  }

  private readonly onScroll = (event: Event): void => {
    if (event.target !== this.menu()?.nativeElement) this.positionMenu();
  };

  private options(): HTMLButtonElement[] {
    return Array.from(this.menu()?.nativeElement.querySelectorAll<HTMLButtonElement>('button') ?? []);
  }

  private close(): void {
    this.menu()?.nativeElement.hidePopover();
    this.trigger()?.nativeElement.focus();
  }
}
