import { Injectable, computed, inject, signal } from '@angular/core';
import type { CardRewards, RewardsTerms } from './card-rewards';
import { LiveApi, type BankStatus, type CurrencyDisplay, type ProfileEntry, type Person, type Snapshot } from './live-api';
import { directory, importableAccounts, profiles } from './fixtures';
import { applyRules, money, normalizeMatch, rememberMerchant, type Account, type DisplayValue, type Category, type CategoryKind, type Profile, type Rule } from './finance';

@Injectable({ providedIn: 'root' })
export class PreviewStore {
  readonly api = inject(LiveApi);
  readonly live = this.api.enabled;
  private readonly data = signal<Profile[]>(this.live ? [] : structuredClone(profiles));
  private readonly liveViewers = signal<Person[]>([]);
  readonly bankStatus = signal<BankStatus[]>([]);
  readonly liveError = signal('');
  private snapshotGeneration = 0;
  readonly sampleRewards = signal<Record<string, CardRewards>>({
    'tony-card': {accountId: 'tony-card', unit: 'points', baseRate: 100, pointValue: 125, balance: 1200000,
      balanceUpdatedAt: '2026-12-01T12:00:00Z', categoryRates: [{categoryId: 'restaurants-bars', rate: 300}], terms: '', recommend: true},
  });
  readonly profileEntries = computed<ProfileEntry[]>(() => this.live ? this.api.session()?.profiles ?? [] :
    this.data().map(({ id, name }) => ({ id, name, owner: id === 'tony' })));
  readonly currencyDisplay = computed(() => this.api.session()?.currencyDisplay ?? null);
  readonly configuredCurrency = computed(() => this.currencyDisplay()?.currency ?? 'USD');
  readonly primaryCurrency = computed(() => {
    const display = this.currencyDisplay();
    return display?.enabled ? display.currency : null;
  });
  readonly budgetRevision = signal(0);
  readonly changingCurrency = signal(false);
  readonly currencyError = signal('');
  readonly person = computed(() => this.api.session()?.user ?? {id: 'tony', name: 'Tony'});

  private readonly selected = signal(this.live ? '' : 'tony');
  private readonly outgoing = signal<string[]>(['alex']);
  readonly activeId = this.selected.asReadonly();
  readonly profile = computed<Profile>(() => this.data().find((entry) => entry.id === this.selected()) ?? {
    id: this.selected(), name: this.profileEntries().find((entry) => entry.id === this.selected())?.name ?? '',
    initials: '', updated: '', accounts: [], transactions: [], categories: [], rules: [],
  });
  readonly isOwner = computed(() => this.profileEntries().some((entry) => entry.id === this.selected() && entry.owner));
  readonly canEdit = computed(() => this.profileEntries().some(entry => entry.id === this.selected() && (entry.owner || entry.canEdit)));
  readonly groups = computed(() => this.profile().categories.filter((category) => category.group));
  readonly categoryChoices = computed(() => {
    const categories = this.profile().categories;
    return categories.filter((category) => !category.parentId).flatMap((category) => category.group
      ? categories.filter((child) => child.parentId === category.id)
      : [category]);
  });
  readonly people = directory;
  readonly available = computed(() => this.people.filter((person) => !this.outgoing().includes(person.id)));
  readonly viewers = computed(() => this.live ? this.liveViewers().map((person) => ({ ...person, initials: this.initials(person.name) })) :
    this.people.filter((person) => this.outgoing().includes(person.id)).map(person => ({...person, canEdit: false})));
  readonly connections = computed(() => importableAccounts.filter((account) =>
    !this.profile().accounts.some((existing) => existing.id === account.id)));

  async initialize(): Promise<void> {
    await this.api.initialize();
    const profile = this.api.session()?.profiles[0];
    if (this.live && profile) await this.selectProfile(profile.id);
  }

  async selectProfile(id: string): Promise<void> {
    if (!this.profileEntries().some((entry) => entry.id === id)) return;
    this.selected.set(id);
    if (this.live) {
      this.data.set([]);
      this.liveViewers.set([]);
      this.bankStatus.set([]);
      await this.refresh();
    }
  }

  async refresh(): Promise<void> {
    if (!this.live || !this.selected()) return;
    const profileId = this.selected();
    const generation = ++this.snapshotGeneration;
    this.liveError.set('');
    try {
      const snapshot = await this.api.profile<Snapshot>(profileId, 'GET', '/snapshot');
      if (generation !== this.snapshotGeneration || profileId !== this.selected()) return;
      const lastImport = snapshot.connections.map((row) => row.lastImportAt ?? '').sort().at(-1);
      this.data.set([{
        ...snapshot, initials: this.initials(snapshot.name),
        updated: lastImport ? new Date(lastImport).toLocaleString() : '',
        transactions: snapshot.transactions.map((row) => ({ ...row, icon: row.transfer ? 'arrow-left-right' : 'wallet' })),
      }]);
      this.liveViewers.set(snapshot.viewers);
      this.bankStatus.set(snapshot.connections);
    } catch (error) {
      if (generation === this.snapshotGeneration) {
        this.data.set([]);
        this.liveViewers.set([]);
        this.bankStatus.set([]);
        this.liveError.set(this.errorText(error));
      }
    }
  }

  async setCurrencyDisplay(currency: string, enabled: boolean): Promise<void> {
    if (this.changingCurrency()) return;
    this.changingCurrency.set(true);
    this.currencyError.set('');
    try {
      const currencyDisplay = await this.api.request<CurrencyDisplay>('PUT', '/api/preferences/currency', {currency, enabled});
      this.api.session.update(session => session ? {...session, currencyDisplay} : null);
      await this.refresh();
    } catch (error) {
      this.currencyError.set(this.errorText(error));
    } finally {
      this.changingCurrency.set(false);
    }
  }

  displayMoney(amount: number, currency: string | undefined, value: DisplayValue | null | undefined, signed = false): string {
    if (value && value.currency === this.primaryCurrency()) return money(value.amount, signed, value.currency);
    return money(amount, signed, currency);
  }

  async grantEmail(email: string, canEdit: boolean): Promise<Person> {
    const person = await this.api.profile<Person>(this.selected(), 'POST', '/viewers', { email, can_edit: canEdit });
    await this.refresh();
    return person;
  }

  async setViewerRole(id: string, canEdit: boolean): Promise<void> {
    await this.api.profile(this.selected(), 'PUT', '/viewers/' + encodeURIComponent(id), {can_edit: canEdit});
    await this.refresh();
  }

  async signOut(): Promise<void> {
    await this.api.request('POST', '/api/logout');
    location.assign('/sign-in');
  }

  async startLink(profileId: string, reconnectId?: string): Promise<{ id: string; url: string }> {
    return this.api.profile(profileId, 'POST', '/links', reconnectId ? { reconnect_item_id: reconnectId } : undefined);
  }

  async completeLink(profileId: string, id: string): Promise<'linked' | 'reconnected' | 'pending' | 'closed'> {
    const response = await this.api.profile<{ state: 'linked' | 'reconnected' | 'pending' | 'closed' }>(profileId, 'POST',
      '/links/' + encodeURIComponent(id) + '/complete');
    if (profileId === this.selected() && (response.state === 'linked' || response.state === 'reconnected')) await this.refresh();
    return response.state;
  }

  async startSync(): Promise<void> {
    await this.api.profile(this.selected(), 'POST', '/sync');
    await this.refresh();
  }

  async renameAccount(id: string, nickname: string | null): Promise<void> {
    const profileId = this.selected();
    const account = this.live ? await this.api.profile<Account>(profileId, 'PATCH', '/accounts/' + encodeURIComponent(id), { nickname }) : null;
    this.data.update(profiles => profiles.map(profile => profile.id === profileId ? {
      ...profile, accounts: profile.accounts.map(previous => previous.id === id ? account ?? {
        ...previous, name: nickname || [...profiles.flatMap(entry => entry.accounts), ...importableAccounts]
          .find(entry => entry.id === id)?.name || previous.name,
      } : previous),
    } : profile));
  }

  async saveCardRewards(profile: string, account: string, terms: RewardsTerms): Promise<CardRewards> {
    if (this.live) {
      return this.api.profile<CardRewards>(profile, 'PUT', '/accounts/' + encodeURIComponent(account) + '/rewards', terms);
    }
    const previous = this.sampleRewards()[account];
    const balanceUpdatedAt = terms.balance === null ? null : previous?.balance === terms.balance && previous.unit === terms.unit
      ? previous.balanceUpdatedAt : new Date().toISOString();
    const saved = {...terms, accountId: account, balanceUpdatedAt};
    this.sampleRewards.update(all => ({...all, [account]: saved}));
    return saved;
  }

  private async write(method: string, path: string, body?: unknown): Promise<string> {
    try {
      await this.api.profile(this.selected(), method, path, body);
      await this.refresh();
      return '';
    } catch (error) {
      return this.errorText(error);
    }
  }

  private errorText(error: unknown): string {
    return error instanceof Error ? error.message : 'Daymark could not complete the request.';
  }

  private initials(name: string): string {
    return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  grant(id: string): void {
    if (this.isOwner() && this.people.some((person) => person.id === id)) {
      this.outgoing.update((all) => all.includes(id) ? all : [...all, id]);
    }
  }

  async revoke(id: string): Promise<string> {
    if (this.live) return this.write('DELETE', '/viewers/' + encodeURIComponent(id));
    if (this.isOwner()) this.outgoing.update((all) => all.filter((entry) => entry !== id));
    return '';
  }

  connect(ids: string[]): void {
    if (!this.isOwner()) return;
    const selected = this.connections().filter((account) => ids.includes(account.id));
    this.changeOwner((profile) => ({ ...profile, accounts: [...profile.accounts, ...selected] }));
  }

  async setCategory(transactionId: string, categoryId: string | null, remember: boolean): Promise<string> {
    if (this.live) {
      const error = await this.write('PATCH', '/transactions/' + encodeURIComponent(transactionId), { category_id: categoryId, remember });
      return error || 'Category updated.';
    }
    const profile = this.profile();
    const row = profile.transactions.find((entry) => entry.id === transactionId);
    if (!this.isOwner() || !row || row.categoryId === categoryId ||
      (categoryId && !this.categoryChoices().some((entry) => entry.id === categoryId))) return '';
    const rules = remember && categoryId && !row.transfer
      ? rememberMerchant(profile.rules, row.merchant, categoryId, crypto.randomUUID()) : profile.rules;
    this.changeOwner((current) => ({
      ...current, rules,
      transactions: current.transactions.map((transaction) => transaction.id === transactionId
        ? { ...transaction, categoryId, categorySource: 'manual', categoryRule: undefined }
        : transaction),
    }));
    return rules === profile.rules ? 'Category updated.' : `Category updated. Rule saved for ${row.merchant}.`;
  }

  async saveCategory(name: string, parentId: string | null, kind: CategoryKind, group: boolean, icon: string | null, id?: string): Promise<string> {
    if (this.live) return this.write(id ? 'PATCH' : 'POST', '/categories' + (id ? '/' + encodeURIComponent(id) : ''),
      { name, parent_id: parentId, kind, group, icon });
    if (!this.isOwner()) return 'This profile is view-only.';
    const value = name.trim().replace(/\s+/g, ' ');
    if (!value || value.length > 48) return 'Enter a name of 1 to 48 characters.';
    const existing = this.profile().categories;
    const parent = existing.find((entry) => entry.id === parentId);
    if (parentId && (!parent?.group || group)) return 'Choose a category group.';
    const type = parent?.kind ?? kind;
    if (this.categoryNameTaken(value, parentId, type, id)) {
      return 'A category with that name already exists at this level.';
    }
    const category: Category = { id: crypto.randomUUID(), name: value, parentId, kind: type, group, icon, tone: parent?.tone ?? 'stone' };
    this.changeOwner((profile) => ({ ...profile, categories: id
      ? profile.categories.map((entry) => entry.id === id ? { ...entry, name: value, icon } : entry)
      : [...profile.categories, category] }));
    return '';
  }

  async moveCategory(id: string, parentId: string | null, beforeId: string | null): Promise<string> {
    if (this.live) return this.write('POST', '/categories/' + encodeURIComponent(id) + '/move',
      { parent_id: parentId, before_id: beforeId });
    if (!this.isOwner()) return 'This profile is view-only.';
    const categories = this.profile().categories;
    const category = categories.find((entry) => entry.id === id);
    const parent = categories.find((entry) => entry.id === parentId);
    if (!category || (parentId && (!parent?.group || category.group))) return 'Choose a category group.';
    const kind = parent?.kind ?? category.kind;
    if (this.categoryNameTaken(category.name, parentId, kind, id)) return 'That group already has a category with this name.';
    const remaining = categories.filter((entry) => entry.id !== id);
    const index = beforeId ? remaining.findIndex((entry) => entry.id === beforeId && entry.parentId === parentId && entry.kind === kind) : remaining.length;
    if (index < 0) return 'Choose a valid list position.';
    const moved = { ...category, parentId, kind };
    this.changeOwner((profile) => ({ ...profile, categories: [...remaining.slice(0, index), moved, ...remaining.slice(index)] }));
    return '';
  }

  async deleteCategory(id: string, replacementId: string | null): Promise<string> {
    if (this.live) return this.write('DELETE', '/categories/' + encodeURIComponent(id) +
      (replacementId ? '?replacement=' + encodeURIComponent(replacementId) : ''));
    if (!this.isOwner()) return 'This profile is view-only.';
    const profile = this.profile();
    if (profile.categories.some((entry) => entry.parentId === id)) return 'Move or delete this group’s categories first.';
    if (replacementId && (id === replacementId || !this.categoryChoices().some((entry) => entry.id === replacementId))) {
      return 'Choose a replacement category.';
    }
    this.changeOwner((current) => ({ ...current,
      categories: current.categories.filter((entry) => entry.id !== id),
      transactions: current.transactions.map((row) => row.categoryId === id
        ? { ...row, categoryId: replacementId, categorySource: 'manual', categoryRule: undefined } : row),
      rules: replacementId
        ? current.rules.map((rule) => rule.categoryId === id ? { ...rule, categoryId: replacementId } : rule)
        : current.rules.filter((rule) => rule.categoryId !== id),
    }));
    return '';
  }

  async saveRule(phrase: string, match: Rule['match'], categoryId: string, priority: number, id?: string, filters?: Rule['filters']): Promise<string> {
    if (this.live) return this.write(id ? 'PUT' : 'POST', '/rules' + (id ? '/' + encodeURIComponent(id) : ''),
      { phrase, match, category_id: categoryId, priority, ...filters, enabled: this.profile().rules.find((rule) => rule.id === id)?.enabled ?? true });
    if (!this.isOwner()) return 'This profile is view-only.';
    const profile = this.profile();
    const value = phrase.trim();
    const normalized = normalizeMatch(value);
    if (!normalized || value.length > 80) return 'Enter a keyword or merchant name up to 80 characters.';
    if (!this.categoryChoices().some((entry) => entry.id === categoryId)) return 'Choose a category.';
    if (!Number.isInteger(priority) || priority < 0 || priority > 100) return 'Enter a priority from 0 to 100.';
    if (profile.rules.some((rule) => rule.id !== id && rule.match === match && normalizeMatch(rule.phrase) === normalized)) {
      return 'A rule already matches this text. Edit that rule to change its category.';
    }
    const existing = profile.rules.find((rule) => rule.id === id);
    const entry: Rule = { id: existing?.id ?? crypto.randomUUID(), phrase: value, match, categoryId, priority,
      enabled: existing?.enabled ?? true, fromCorrection: existing?.fromCorrection ?? false };
    this.changeOwner((current) => ({ ...current, rules: existing
      ? current.rules.map((rule) => rule.id === id ? entry : rule)
      : [entry, ...current.rules] }));
    return '';
  }

  async setRuleEnabled(id: string, enabled: boolean): Promise<string> {
    if (this.live) {
      const rule = this.profile().rules.find((entry) => entry.id === id);
      return rule ? this.write('PUT', '/rules/' + encodeURIComponent(id), { ...rule, ...rule.filters, category_id: rule.categoryId, enabled }) : '';
    }
    if (!this.isOwner()) return '';
    this.changeOwner((profile) => ({ ...profile, rules: profile.rules.map((rule) =>
      rule.id === id ? { ...rule, enabled } : rule) }));
    return '';
  }

  async removeRule(id: string): Promise<string> {
    if (this.live) return this.write('DELETE', '/rules/' + encodeURIComponent(id));
    if (!this.isOwner()) return '';
    this.changeOwner((profile) => ({ ...profile, rules: profile.rules.filter((rule) => rule.id !== id) }));
    return '';
  }

  async applyCategoryRules(): Promise<number> {
    if (this.live) {
      const result = await this.api.profile<{changed: number}>(this.selected(), 'POST', '/rules/apply');
      await this.refresh();
      return result.changed;
    }
    if (!this.isOwner()) return 0;
    const profile = this.profile();
    const transactions = profile.transactions.map((row) => applyRules(row, profile.rules));
    const changed = transactions.filter((row, index) => row.categoryId !== profile.transactions[index].categoryId).length;
    this.changeOwner((current) => ({ ...current, transactions }));
    return changed;
  }

  private changeOwner(change: (profile: Profile) => Profile): void {
    this.data.update((all) => all.map((entry) => entry.id === 'tony' ? change(entry) : entry));
  }

  private categoryNameTaken(name: string, parentId: string | null, kind: CategoryKind, id?: string): boolean {
    const normalized = normalizeMatch(name);
    return normalized === 'uncategorized' || this.profile().categories.some((entry) =>
      entry.id !== id && entry.parentId === parentId && entry.kind === kind && normalizeMatch(entry.name) === normalized);
  }
}
