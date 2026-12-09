import { Component, ElementRef, Injector, afterNextRender, computed, effect, inject, input, output, signal, untracked, viewChild } from '@angular/core';
import { dateLabel, money, type Account } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { errorText, WorkflowResource } from './workflow-tools';

type AssetType = 'equity' | 'commodity' | 'custom';
type Pricing = 'market' | 'manual';

interface Position {
  id: string; symbol: string; description: string; currency: string; quantity: string;
  quote: string; costBasis: string | null; marketValue: string; unrealizedPnl: string | null;
  pricing: Pricing; assetType: AssetType; valuationDate: string; marketUnit?: string; fxRateDate?: string;
}

interface Match { symbol: string; name: string; currency: string; kind: 'equity'; exchange: string }
interface Holdings { marketConfigured: boolean; cashBalance: number; holdingsValue: number; holdings: Position[] }
interface Draft { id: string; position?: Position }

@Component({
  selector: 'daymark-manual-holdings',
  imports: [Icon, Modal],
  templateUrl: './manual-holdings.html',
  styleUrl: './manual-holdings.css',
})
export class ManualHoldings {
  private readonly store = inject(PreviewStore);
  private readonly injector = inject(Injector);
  private readonly searchInput = viewChild<ElementRef<HTMLInputElement>>('query');
  readonly account = input.required<Account>();
  readonly changed = output<void>();
  readonly resource = new WorkflowResource<Holdings>(this.store, () => this.path());
  readonly draft = signal<Draft | null>(null);
  readonly remove = signal<Position | null>(null);
  readonly pricing = signal<Pricing>('manual');
  readonly results = signal<Match[]>([]);
  readonly choice = signal<Match | null>(null);
  readonly lookupError = signal('');
  readonly searching = signal(false);
  readonly searched = signal(false);
  readonly refreshing = signal(false);
  readonly supportsMarketCurrency = computed(() => ['USD', 'EUR'].includes(this.account().currency ?? ''));
  readonly hasMarketHoldings = computed(() => this.supportsMarketCurrency()
    && (this.resource.data()?.holdings.some(row => row.pricing === 'market' && row.assetType === 'equity'
      && (row.currency === 'USD' || row.marketUnit === 'USD')) ?? false));
  readonly canPriceDraft = computed(() => this.supportsMarketCurrency()
    && this.draft()?.position?.assetType !== 'commodity' && this.resource.data()?.marketConfigured === true);
  readonly date = dateLabel;
  readonly money = money;
  private request = 0;

  constructor() {
    effect(() => {
      this.account().id;
      this.store.activeId();
      untracked(() => {
        this.close();
        this.remove.set(null);
        void this.resource.load();
      });
    });
  }

  open(position?: Position): void {
    this.resource.error.set('');
    this.clearSearch();
    this.draft.set({id: position?.id ?? crypto.randomUUID(), position});
    this.pricing.set(position?.pricing ?? (this.canPriceDraft() ? 'market' : 'manual'));
    this.choice.set(position?.pricing === 'market' && this.canPriceDraft() ? {
      symbol: position.symbol, name: position.description, currency: position.marketUnit ?? position.currency, kind: 'equity', exchange: '',
    } : null);
  }

  close(): void {
    this.draft.set(null);
    this.clearSearch();
  }

  selectAsset(match: Match, quantity: HTMLInputElement): void {
    this.choice.set(match);
    quantity.focus();
  }

  changeAsset(): void {
    this.choice.set(null);
    this.clearSearch();
    afterNextRender(() => this.searchInput()?.nativeElement.focus(), {injector: this.injector});
  }

  private clearSearch(): void {
    this.request++;
    this.results.set([]);
    this.searched.set(false);
    this.searching.set(false);
    this.lookupError.set('');
  }

  async search(query: string): Promise<void> {
    if (!query.trim()) return;
    const request = ++this.request;
    this.choice.set(null);
    this.searching.set(true);
    this.searched.set(false);
    this.results.set([]);
    this.lookupError.set('');
    try {
      const params = new URLSearchParams({query: query.trim()});
      const rows = await this.store.api.profile<Match[]>(this.store.activeId(), 'GET', this.path() + '/search?' + params);
      if (request === this.request) {
        this.results.set(rows);
        this.searched.set(true);
      }
    } catch (error) {
      if (request === this.request) this.lookupError.set(errorText(error));
    } finally {
      if (request === this.request) this.searching.set(false);
    }
  }

  async save(form: HTMLFormElement): Promise<void> {
    const draft = this.draft();
    const match = this.choice();
    const market = this.pricing() === 'market';
    if (!draft || this.resource.saving() || (market && (!this.canPriceDraft() || !match))) return;
    const fields = new FormData(form);
    const saved = await this.resource.save('PUT', this.path() + '/' + draft.id, {
      name: market ? match?.name : fields.get('name'),
      quantity: fields.get('quantity'),
      cost_basis: fields.get('basis') || null,
      unit_price: market ? null : fields.get('price'),
      market_symbol: market ? match?.symbol : null,
      asset_type: market ? match?.kind : 'custom',
    }, draft.position ? 'Holding updated.' : 'Holding added.');
    if (saved) {
      this.close();
      await this.accountChanged();
    }
  }

  async delete(position: Position): Promise<void> {
    if (await this.resource.save('DELETE', this.path() + '/' + position.id, undefined, 'Holding removed.')) {
      this.remove.set(null);
      await this.accountChanged();
    }
  }

  async refresh(): Promise<void> {
    if (this.refreshing()) return;
    this.refreshing.set(true);
    this.resource.error.set('');
    this.resource.status.set('');
    const profile = this.store.activeId();
    try {
      const report = await this.store.api.profile<{unavailable: string[]}>(profile, 'POST', this.path() + '/refresh');
      if (profile !== this.store.activeId()) return;
      await this.resource.load();
      this.resource.status.set(report.unavailable.length
        ? 'Some quotes were unavailable. Their last recorded values were kept.'
        : 'Market quotes refreshed.');
      await this.accountChanged();
    } catch (error) {
      if (profile === this.store.activeId()) this.resource.error.set(errorText(error));
    } finally {
      this.refreshing.set(false);
    }
  }

  private async accountChanged(): Promise<void> {
    await this.store.refresh();
    this.changed.emit();
  }

  private path(): string {
    return '/accounts/' + encodeURIComponent(this.account().id) + '/manual-holdings';
  }
}
