import { Component, DestroyRef, HostListener, computed, effect, inject, signal } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Icon } from './icon';
import { ConnectionDialog } from './connection-dialog';
import { PreviewStore } from './preview-store';
import { Brand } from './ui';

@Component({
  selector: 'daymark-shell',
  imports: [Brand, RouterLink, RouterLinkActive, RouterOutlet, Icon, ConnectionDialog],
  templateUrl: './shell.html',
})
export class Shell {
  readonly store = inject(PreviewStore);
  private readonly router = inject(Router);
  private readonly destroy = inject(DestroyRef);
  private readonly viewport = matchMedia('(max-width: 720px)');
  readonly small = signal(this.viewport.matches);
  readonly desktopCollapsed = signal(false);
  readonly mobileOpen = signal(false);
  readonly showConnection = signal(false);
  readonly message = signal('');
  readonly collapsed = computed(() => this.small() ? !this.mobileOpen() : this.desktopCollapsed());
  readonly items = [
    { route: '/overview', label: 'Overview', icon: 'house' },
    { route: '/accounts', label: 'Accounts', icon: 'accounts' },
    { route: '/transactions', label: 'Transactions', icon: 'arrow-left-right' },
    { route: '/sharing', label: 'Sharing', icon: 'sharing' },
    { route: '/settings', label: 'Settings', icon: 'settings' },
  ] as const;

  constructor() {
    const update = (event: MediaQueryListEvent) => {
      this.small.set(event.matches);
      this.mobileOpen.set(false);
    };
    this.viewport.addEventListener('change', update);
    this.destroy.onDestroy(() => this.viewport.removeEventListener('change', update));
    effect(() => {
      if (!this.store.isOwner()) this.showConnection.set(false);
    });
  }

  toggle(): void {
    if (this.small()) this.mobileOpen.update((open) => !open);
    else this.desktopCollapsed.update((closed) => !closed);
  }

  @HostListener('document:keydown.escape')
  closeSidebar(): void {
    this.mobileOpen.set(false);
  }

  profileChanged(event: Event): void {
    void this.store.selectProfile((event.target as HTMLSelectElement).value);
    this.message.set('');
    this.closeSidebar();
  }

  // Child pages can open the same connection workflow from their page header.
  openConnection(): void {
    if (this.store.isOwner()) this.showConnection.set(true);
  }

  accountAdded(): void {
    this.showConnection.set(false);
    this.message.set(this.store.live ? 'Bank connected. The first sync may take a few minutes.' : 'Sample accounts added.');
    void this.router.navigate(['/accounts']);
  }

  async signOut(): Promise<void> {
    try { await this.store.signOut(); }
    catch { this.message.set('Daymark could not sign you out.'); }
  }
}
