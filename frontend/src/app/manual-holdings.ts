import { Component, ElementRef, Injector, afterNextRender, computed, effect, inject, input, output, signal, untracked, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, formatDecimal, money, type Account } from './finance';
import { Icon } from './icon';
import { FormSelect } from './form-select';
import { FormSwitch } from './form-switch';
import { CurrencyReadout } from './currency-readout';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { dateKey, errorText, WorkflowResource } from './workflow-tools';

type TrackedKind = 'trading_card' | 'watch' | 'crypto' | 'motorcycle' | 'rv' | 'real_estate';
type ManualAssetKind = TrackedKind | 'custom' | 'physical';
type AssetType = 'equity' | 'commodity' | 'coin' | ManualAssetKind;
type Pricing = 'market' | 'manual' | 'metal';
type Metal = 'gold' | 'silver';

function isTrackedKind(kind: ManualAssetKind): kind is TrackedKind {
  return kind !== 'custom' && kind !== 'physical';
}

interface CoinMatch { slug: string; name: string; metal: Metal; fineOunces: string; source?: 'royal-mint' | 'bullion-price-check'; sourceUrl?: string; }
interface CoinDetails {
  metal: Metal; fineOunces: string; weight?: string; unit?: 'g' | 'ozt'; purity?: string;
  slug?: string; name?: string; spotAsOf: string;
  source?: CoinMatch['source']; sourceUrl?: string;
}
interface DealerOffers {
  currency: string;
  sourceUrl: string;
  offers: {dealer: string; price: string; checkedAt: string}[];
}

interface AssetField { name: string; label: string; placeholder?: string; max?: number; min?: number }
const VEHICLE_FIELDS: AssetField[] = [
  {name: 'brand', label: 'Make'}, {name: 'model', label: 'Model'},
  {name: 'year', label: 'Model year', min: 1900, max: 2100},
  {name: 'mileage', label: 'Mileage (mi)', min: 0, max: 2000000},
];
const TRACKED_ASSETS: Record<TrackedKind, {label: string; provider: string; fields: AssetField[]}> = {
  trading_card: {label: 'Trading card', provider: 'PriceCharting',
    fields: [{name: 'reference', label: 'PriceCharting product ID', placeholder: 'Optional for manual tracking'}]},
  watch: {label: 'Watch', provider: 'WatchCharts', fields: [
    {name: 'brand', label: 'Brand'}, {name: 'reference', label: 'Reference number or WatchCharts UUID'},
  ]},
  crypto: {label: 'Crypto', provider: 'CoinGecko',
    fields: [{name: 'reference', label: 'CoinGecko asset ID', placeholder: 'e.g. bitcoin or ethereum'}]},
  motorcycle: {label: 'Motorcycle', provider: 'MarketCheck', fields: VEHICLE_FIELDS},
  rv: {label: 'RV', provider: 'MarketCheck', fields: VEHICLE_FIELDS},
  real_estate: {label: 'Real estate', provider: 'RentCast',
    fields: [{name: 'address', label: 'Property address', placeholder: 'Street, city, state, postal code'}]},
};
interface AssetEstimate {
  source: string; amount: string; currency: string; label: string; asOf: string;
  low: string | null; high: string | null; count: number | null; match: string | null;
}

interface Position {
  id: string; symbol: string; description: string; currency: string; quantity: string;
  quote: string; costBasis: string | null; marketValue: string; unrealizedPnl: string | null;
  originalValue?: {amount: string; currency: string; recordedAt: string; rateDate: string | null};
  pricing: Pricing | 'crypto'; assetType: AssetType; valuationDate: string; marketUnit?: string; fxRateDate?: string;
  coin?: CoinDetails;
  asset?: {kind: TrackedKind} & Record<string, string | number | boolean>;
  appraisal?: {active: boolean};
  referenceValuation?: {quote: string};
}

interface Match { symbol: string; name: string; currency: string; kind: 'equity'; exchange: string }
interface Holdings {
  currency: string; marketConfigured: boolean; cashBalance: number; holdingsValue: number; holdings: Position[];
  assetProviders: Partial<Record<TrackedKind, boolean>>;
}
interface Draft { id: string; position?: Position }

@Component({
  selector: 'daymark-manual-holdings',
  imports: [Icon, Modal, FormSelect, FormSwitch, RouterLink],
  templateUrl: './manual-holdings.html',
  styleUrl: './manual-holdings.css',
})
export class ManualHoldings {
  private readonly store = inject(PreviewStore);
  readonly readout = inject(CurrencyReadout);
  private readonly injector = inject(Injector);
  private readonly searchInput = viewChild<ElementRef<HTMLInputElement>>('query');
  readonly account = input.required<Account>();
  readonly changed = output<void>();
  readonly resource = new WorkflowResource<Holdings>(this.store, () => this.path());
  readonly draft = signal<Draft | null>(null);
  readonly remove = signal<Position | null>(null);
  readonly pricing = signal<Pricing>('manual');
  readonly assetKind = signal<ManualAssetKind>('custom');
  readonly trackedAssets = TRACKED_ASSETS;
  readonly assetKinds = Object.keys(TRACKED_ASSETS) as TrackedKind[];
  readonly inPhysicalInventory = (position: Position) => position.pricing === 'metal' ||
    ['coin', 'trading_card', 'watch', 'real_estate', 'physical'].includes(position.assetType);
  readonly selectedAsset = computed(() => {
    const kind = this.assetKind();
    return isTrackedKind(kind) ? TRACKED_ASSETS[kind] : null;
  });
  readonly assetConfigured = computed(() => this.resource.data()?.assetProviders?.[this.assetKind() as TrackedKind] === true);
  readonly autoCrypto = signal(false);
  readonly estimate = signal<AssetEstimate | null>(null);
  readonly estimating = signal(false);
  readonly estimateError = signal('');
  readonly results = signal<Match[]>([]);
  readonly choice = signal<Match | null>(null);
  readonly coinResults = signal<CoinMatch[]>([]);
  readonly selectedCoin = signal<CoinMatch | null>(null);
  readonly dealerPosition = signal<Position | null>(null);
  readonly dealerOffers = signal<DealerOffers | null>(null);
  readonly dealerLoading = signal(false);
  readonly dealerError = signal('');
  readonly lookupError = signal('');
  readonly searching = signal(false);
  readonly searched = signal(false);
  readonly refreshing = signal(false);
  readonly supportsMarketCurrency = computed(() => ['USD', 'EUR'].includes(this.account().currency ?? ''));
  readonly hasMarketHoldings = computed(() => this.supportsMarketCurrency()
    && (this.resource.data()?.holdings.some(row => row.pricing === 'market' && row.assetType === 'equity'
      && (row.currency === 'USD' || row.marketUnit === 'USD')) ?? false));
  readonly hasCoinHoldings = computed(() => this.resource.data()?.holdings.some(row => row.pricing === 'metal') ?? false);
  readonly hasCryptoHoldings = computed(() => this.resource.data()?.holdings.some(row => row.pricing === 'crypto') ?? false);
  readonly sourceCurrencies = computed(() => [...new Set([
    this.account().currency ?? 'USD', ...(this.store.currencyDisplay()?.supported ?? ['EUR', 'USD']),
  ])].sort());
  readonly canPriceDraft = computed(() => this.supportsMarketCurrency()
    && this.draft()?.position?.assetType !== 'commodity' && this.resource.data()?.marketConfigured === true);
  readonly date = dateLabel;
  private readonly dealerTime = new Intl.DateTimeFormat('en-US', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
  });
  readonly decimal = formatDecimal;
  readonly money = money;
  private request = 0;
  private estimateRequest = 0;

  constructor() {
    effect(() => {
      const holdings = this.resource.data();
      if (!this.store.primaryCurrency() || !holdings) return;
      const days = [{currency: holdings.currency, date: dateKey()}];
      days.push(...holdings.holdings.map(position => position.originalValue
        ? {currency: position.originalValue.currency, date: position.originalValue.recordedAt.slice(0, 10)}
        : {currency: position.currency, date: position.valuationDate}));
      untracked(() => void this.readout.load(days));
    });
    effect(() => {
      this.account().id;
      this.store.activeId();
      untracked(() => {
        this.close();
        this.closeDealers();
        this.remove.set(null);
        void this.resource.load();
      });
    });
  }

  holdingValue(position: Position): string {
    if (position.pricing === 'metal') return money(Number(position.marketValue) * 100, false, 'EUR');
    const original = position.originalValue;
    const value = original
      ? this.readout.amount(Number(original.amount) * Number(position.quantity) * 100,
                            original.currency, original.recordedAt.slice(0, 10))
      : this.readout.amount(Number(position.marketValue) * 100, position.currency, position.valuationDate);
    return value === null ? money(Number(position.marketValue) * 100, false, position.currency)
      : money(value, false, this.store.primaryCurrency()!);
  }

  open(position?: Position): void {
    this.resource.error.set('');
    this.clearSearch();
    this.resetEstimate();
    this.draft.set({id: position?.id ?? crypto.randomUUID(), position});
    this.assetKind.set(position?.asset?.kind ?? (position?.assetType === 'physical' ? 'physical'
      : this.account().isCrypto ? 'crypto' : 'custom'));
    this.autoCrypto.set(position?.pricing === 'crypto');
    this.pricing.set(this.account().isCrypto || position?.pricing === 'crypto' ? 'manual'
      : position?.pricing ?? (this.canPriceDraft() ? 'market' : 'manual'));
    this.selectedCoin.set(position?.coin?.slug ? {
      slug: position.coin.slug, name: position.coin.name ?? position.description,
      metal: position.coin.metal, fineOunces: position.coin.fineOunces,
      source: position.coin.source, sourceUrl: position.coin.sourceUrl,
    } : null);
    this.choice.set(position?.pricing === 'market' && this.canPriceDraft() ? {
      symbol: position.symbol, name: position.description, currency: position.marketUnit ?? position.currency, kind: 'equity', exchange: '',
    } : null);
  }

  close(): void {
    this.draft.set(null);
    this.resetEstimate();
    this.clearSearch();
  }

  setPricing(pricing: Pricing): void {
    if (pricing === this.pricing()) return;
    this.clearSearch();
    this.resetEstimate();
    this.pricing.set(pricing);
  }

  setAssetKind(kind: string): void {
    this.assetKind.set(kind as ManualAssetKind);
    this.autoCrypto.set(false);
    this.resetEstimate();
  }

  resetEstimate(): void {
    this.estimateRequest++;
    this.estimate.set(null);
    this.estimateError.set('');
    this.estimating.set(false);
  }

  private assetInput(fields: FormData, kind: TrackedKind) {
    const details: Record<string, string | number | boolean> = {kind, auto_price: this.autoCrypto()};
    for (const field of TRACKED_ASSETS[kind].fields) {
      const value = String(fields.get(field.name) ?? '').trim();
      if (value) details[field.name] = field.min === undefined ? value : Number(value);
    }
    for (const name of ['country', 'grade', 'notes']) {
      const value = String(fields.get(name) ?? '').trim();
      if (value) details[name] = value;
    }
    return details;
  }

  async previewAsset(form: HTMLFormElement): Promise<void> {
    const kind = this.assetKind();
    if (!isTrackedKind(kind) || !this.assetConfigured() || this.estimating()) return;
    this.resetEstimate();
    const request = this.estimateRequest;
    this.estimating.set(true);
    try {
      const estimate = await this.store.api.profile<AssetEstimate>(this.store.activeId(), 'POST',
        this.path() + '/asset-price', this.assetInput(new FormData(form), kind));
      if (request === this.estimateRequest) this.estimate.set(estimate);
    } catch (error) {
      if (request === this.estimateRequest) this.estimateError.set(errorText(error));
    } finally {
      if (request === this.estimateRequest) this.estimating.set(false);
    }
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
    this.coinResults.set([]);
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

  selectCoin(coin: CoinMatch): void {
    this.selectedCoin.set(coin);
    this.clearSearch();
  }

  async searchCoins(query: string): Promise<void> {
    this.clearSearch();
    if (!query.trim()) return;
    const request = this.request;
    this.searching.set(true);
    try {
      const params = new URLSearchParams({query: query.trim()});
      const matches = await this.store.api.profile<CoinMatch[]>(this.store.activeId(), 'GET', this.path() + '/coins?' + params);
      if (request === this.request) {
        this.coinResults.set(matches);
        this.searched.set(true);
      }
    } catch (error) {
      if (request === this.request) this.lookupError.set(errorText(error));
    } finally {
      if (request === this.request) this.searching.set(false);
    }
  }

  async showDealers(position: Position): Promise<void> {
    this.dealerPosition.set(position);
    this.dealerOffers.set(null);
    this.dealerError.set('');
    this.dealerLoading.set(true);
    try {
      const offers = await this.store.api.profile<DealerOffers>(
        this.store.activeId(), 'GET', this.path() + '/' + position.id + '/dealer-offers');
      if (this.dealerPosition() === position) this.dealerOffers.set(offers);
    } catch (error) {
      if (this.dealerPosition() === position) this.dealerError.set(errorText(error));
    } finally {
      if (this.dealerPosition() === position) this.dealerLoading.set(false);
    }
  }

  closeDealers(): void {
    this.dealerPosition.set(null);
  }

  dealerCheckedAt(iso: string): string {
    return this.dealerTime.format(new Date(iso));
  }

  async save(form: HTMLFormElement): Promise<void> {
    const draft = this.draft();
    const match = this.choice();
    const market = this.pricing() === 'market';
    const metal = this.pricing() === 'metal';
    const kind = this.assetKind();
    if (!draft || this.resource.saving() || (market && (!this.canPriceDraft() || !match))) return;
    const fields = new FormData(form);
    const asset = !market && !metal && isTrackedKind(kind) ? this.assetInput(fields, kind) : null;
    const quoted = market || metal || asset?.['auto_price'] === true;
    const selected = this.selectedCoin();
    const coin = metal ? selected ? {catalog_slug: selected.slug} : {
      metal: fields.get('metal'), weight: fields.get('weight'), unit: fields.get('weight_unit'), purity: fields.get('purity'),
    } : null;
    const saved = await this.resource.save('PUT', this.path() + '/' + draft.id, {
      name: market ? match?.name : selected && metal ? selected.name : fields.get('name'),
      quantity: fields.get('quantity'),
      cost_basis: fields.get('basis') || null,
      unit_price: quoted ? null : fields.get('price'),
      unit_currency: quoted ? null : fields.get('unit_currency'),
      market_symbol: market ? match?.symbol : null,
      asset_type: metal ? 'coin' : market ? match?.kind : kind,
      coin, asset,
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
