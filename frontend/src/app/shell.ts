import { Component, ElementRef, HostListener, Injector, afterNextRender, computed, effect, inject, signal, viewChild } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Assistant, type AssistantConfig } from './assistant';
import { Icon } from './icon';
import { ConnectionDialog, type ConnectionResult } from './connection-dialog';
import type { BankStatus } from './live-api';
import { PreviewStore } from './preview-store';
import { ProfileSwitcher } from './profile-switcher';
import { Brand } from './ui';
import { viewportMatches } from './viewport';

@Component({
  selector: 'daymark-shell',
  imports: [Assistant, Brand, RouterLink, RouterLinkActive, RouterOutlet, Icon, ConnectionDialog, ProfileSwitcher],
  templateUrl: './shell.html',
})
export class Shell {
  readonly store = inject(PreviewStore);
  private readonly router = inject(Router);
  private readonly injector = inject(Injector);
  private readonly drawerToggle = viewChild<ElementRef<HTMLButtonElement>>('drawerToggle');
  private drawerOpener: HTMLElement | null = null;
  readonly assistant = signal<AssistantConfig | null>(null);
  readonly compact = viewportMatches('(max-width: 1080px)');
  readonly desktopCollapsed = signal(false);
  readonly mobileOpen = signal(false);
  readonly showConnection = signal(false);
  readonly reconnectTarget = signal<BankStatus | null>(null);
  readonly connectionProvider = signal<'enablebank' | null>(null);
  readonly message = signal('');
  readonly drawerOpen = computed(() => this.compact() && this.mobileOpen());
  readonly collapsed = computed(() => this.compact() ? !this.drawerOpen() : this.desktopCollapsed());
  readonly items = computed(() => ([
    { route: '/overview', label: 'Overview', icon: 'house' },
    { route: '/accounts', label: 'Accounts', icon: 'accounts' },
    { route: '/investments', label: 'Investments', icon: 'cash-flow' },
    { route: '/transactions', label: 'Transactions', icon: 'arrow-left-right' },
    { route: '/review', label: 'Review', icon: 'review' },
    { route: '/recurring', label: 'Recurring', icon: 'calendar' },
    { route: '/budget', label: 'Budget', icon: 'piggy-bank' },
    { route: '/reports', label: 'Reports', icon: 'reports' },
    { route: '/taxes', label: 'Taxes', icon: 'landmark' },
    { route: '/goals', label: 'Goals', icon: 'goal' },
    { route: '/debts', label: 'Debts', icon: 'hand-coins' },
    { route: '/warranties', label: 'Warranties', icon: 'shield-check' },
    { route: '/sharing', label: 'Sharing', icon: 'sharing' },
    { route: '/settings', label: 'Settings', icon: 'settings' },
    { route: '/admin', label: 'Admin', icon: 'lock-keyhole' },
  ] as const).filter(item => item.route === '/admin'
    ? this.store.api.session()?.admin === true
    : this.store.isOwner() || !['/review', '/taxes', '/debts', '/warranties'].includes(item.route)));

  constructor() {
    effect(onCleanup => {
      const profile = this.store.activeId();
      this.store.api.assistantRevision();
      this.assistant.set(null);
      if (!this.store.live || !profile || !this.store.isOwner() || !this.store.api.online()) return;
      let stale = false;
      onCleanup(() => { stale = true; });
      void this.store.api.profile<AssistantConfig | null>(profile, 'GET', '/ai/assistant')
        .then(config => { if (!stale) this.assistant.set(config); })
        .catch(() => { /* The assistant is optional. Keep the rest of Daymark available. */ });
    });
    effect(() => {
      if (!this.compact()) this.mobileOpen.set(false);
    });
    effect(() => {
      if (!this.store.isOwner()) this.showConnection.set(false);
    });
  }

  toggle(): void {
    if (!this.compact()) {
      this.desktopCollapsed.update((closed) => !closed);
    } else if (this.drawerOpen()) {
      this.closeSidebar();
    } else {
      this.drawerOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      this.mobileOpen.set(true);
      afterNextRender(() => this.drawerToggle()?.nativeElement.focus(), { injector: this.injector });
    }
  }

  @HostListener('document:keydown.escape')
  closeSidebar(): void {
    if (!this.drawerOpen()) return;
    this.mobileOpen.set(false);
    const opener = this.drawerOpener;
    this.drawerOpener = null;
    afterNextRender(() => opener?.focus(), { injector: this.injector });
  }

  profileChanged(id: string): void {
    this.showConnection.set(false);
    void this.store.selectProfile(id);
    this.message.set('');
    this.closeSidebar();
  }

  // Child pages can open the same connection workflow from their page header.
  openConnection(target: BankStatus | null = null, provider: 'enablebank' | null = null): void {
    if (!this.store.isOwner()) return;
    this.reconnectTarget.set(target);
    this.connectionProvider.set(provider);
    this.showConnection.set(true);
  }

  accountAdded(result: ConnectionResult): void {
    this.showConnection.set(false);
    const message = result.provider === 'ibkr' ? 'Interactive Brokers saved. The first sync was requested.'
      : result.provider === 'manual' ? 'Manual account added.'
      : result.provider === 'car' ? 'Car added.'
      : this.reconnectTarget() ? 'Bank reconnected. A new sync was requested.'
      : this.store.live ? 'Bank connected. The first sync may take a few minutes.' : 'Sample accounts added.';
    this.message.set(message);
    void this.router.navigate(['/accounts'], result.accountId ? { queryParams: { selected: result.accountId } } : {});
  }

  async signOut(): Promise<void> {
    try { await this.store.signOut(); }
    catch { this.message.set('Daymark could not sign you out.'); }
  }
}
