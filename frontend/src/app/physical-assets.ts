import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { formatDecimal, money } from './finance';
import { FormSelect } from './form-select';
import { FormSwitch } from './form-switch';
import { Icon } from './icon';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, WorkflowResource } from './workflow-tools';

interface Appraisal { currency: string; unitValue: string; date: string; note: string; active: boolean }
interface Holding {
  id: string; description: string; assetType: string; quantity: string; marketValue: string; quote: string;
  costBasis: string | null; currency: string; valuationDate: string; pricing: string;
  coin?: { slug?: string; source?: string }; appraisal?: Appraisal;
  referenceValuation?: { marketValue: string; quote: string; valuationDate: string };
}
interface Asset { accountId: string; accountName: string; holding: Holding }
interface Valuation {
  date: string; currency: string; value: string; unitValue: string; quantity: string; source: string;
}
interface Lot { id: string; date: string | null; quantity: string; amount: string | null; remaining: string }
interface Sale { id: string; date: string; quantity: string; amount: string; gain: string | null }
interface LinkedRecord { id: string; name: string; date: string }
interface Detail extends Asset {
  history: Valuation[]; lots: Lot[]; sales: Sale[];
  purchase: LinkedRecord | null; warranty: LinkedRecord | null; files: EvidenceFile[];
}
interface DealerPrices { sourceUrl: string; currency: string; offers: {dealer: string; price: string; checkedAt: string}[] }
interface EvidenceFile { id?: string; name: string; url: string }
type DialogKind = 'movement' | 'appraisal' | 'links' | 'remove-file';

@Component({
  selector: 'daymark-physical-assets',
  imports: [FormSelect, FormSwitch, Icon, Modal, NetWorthChart, PageTitle, RouterLink],
  templateUrl: './physical-assets.html',
  styleUrl: './physical-assets.css',
})
export default class PhysicalAssets {
  readonly store = inject(PreviewStore);
  private readonly linkedHolding = inject(ActivatedRoute).snapshot.queryParamMap.get('holding');
  readonly inventory = new WorkflowResource<Asset[]>(this.store, () => '/physical-assets');
  readonly selected = signal<Asset | null>(null);
  private readonly path = computed(() => {
    const selection = this.selected();
    return selection ? `/physical-assets/${selection.accountId}/${selection.holding.id}` : '';
  });
  readonly detail = new WorkflowResource<Detail>(this.store, this.path);
  readonly dialog = signal<DialogKind | null>(null);
  readonly movementKind = signal('purchase');
  readonly appraisalActive = signal(false);
  readonly selectedPurchase = signal<LinkedRecord | null>(null);
  readonly selectedWarranty = signal<LinkedRecord | null>(null);
  readonly selectedFile = signal<EvidenceFile | null>(null);
  readonly matches = signal<{purchases: LinkedRecord[]; warranties: LinkedRecord[]} | null>(null);
  readonly finding = signal(false);
  readonly operationError = signal('');
  readonly offers = signal<DealerPrices | null>(null);
  readonly loadingOffers = signal(false);
  readonly offersError = signal('');
  readonly today = dateKey();
  readonly money = money;
  readonly day = (value: string) => dayLabel(value, { month: 'short', day: 'numeric', year: 'numeric' });
  readonly quantity = formatDecimal;
  readonly chart = computed(() => {
    const selected = this.detail.data();
    return selected?.history.filter(row => row.currency === selected.holding.currency)
      .map(row => ({date: row.date, balance: this.cents(row.value)})) ?? [];
  });
  readonly latestChange = computed(() => {
    const selected = this.detail.data();
    if (!selected) return null;
    const points = selected.history.filter(row => row.currency === selected.holding.currency);
    const previous = points.at(-2), latest = points.at(-1);
    if (!previous || !latest) return null;
    const quantityChange = Math.round((Number(latest.quantity) - Number(previous.quantity)) * Number(previous.unitValue) * 100);
    return {quantity: quantityChange, unitPrice: this.cents(latest.value) - this.cents(previous.value) - quantityChange,
      since: previous.date};
  });
  readonly canAssignOpening = computed(() => {
    const detail = this.detail.data();
    if (!detail || detail.sales.length) return false;
    const available = detail.lots.find(lot => lot.id === 'opening')?.remaining;
    return Number(available ?? (detail.lots.length ? 0 : detail.holding.quantity)) > 0;
  });
  private searchRevision = 0;

  constructor() {
    effect(() => {
      this.store.activeId();
      if (this.store.isOwner()) untracked(() => void this.inventory.load());
    });
    effect(() => {
      const items = this.inventory.data();
      if (!items) return;
      const selected = this.selected();
      if (!selected || !items.some(item => this.identity(item) === this.identity(selected))) {
        this.select(items.find(item => item.holding.id === this.linkedHolding) ?? items[0] ?? null);
      }
    });
    effect(() => {
      if (this.store.isOwner() && this.path()) untracked(() => void this.detail.load());
    });
  }

  identity(item: Asset): string { return item.accountId + '/' + item.holding.id; }

  select(item: Asset | null): void {
    if (item && this.path() === '/physical-assets/' + this.identity(item)) return;
    if (this.detail.saving()) return;
    this.selected.set(item);
    this.offers.set(null);
    this.offersError.set('');
    this.loadingOffers.set(false);
  }

  cents(amount: string): number { return Math.round(Number(amount) * 100); }

  label(holding: Holding): string {
    const labels: Record<string, string> = {
      coin: 'Gold or silver coins', trading_card: 'Trading cards', watch: 'Watch', real_estate: 'Real estate',
      physical: 'Personal property',
    };
    return labels[holding.assetType] ?? 'Physical asset';
  }

  source(value: string): string {
    return value === 'appraisal' ? 'Appraisal' : value === 'metal' ? 'Metal value' : 'Recorded value';
  }

  open(kind: DialogKind): void {
    const detail = this.detail.data();
    if (!detail) return;
    this.operationError.set('');
    this.matches.set(null);
    this.selectedPurchase.set(detail.purchase);
    this.selectedWarranty.set(detail.warranty);
    this.appraisalActive.set(detail.holding.appraisal?.active ?? false);
    this.movementKind.set('purchase');
    this.dialog.set(kind);
  }

  dismiss(): void {
    if (this.detail.saving()) return;
    this.searchRevision++;
    this.finding.set(false);
    this.dialog.set(null);
  }

  async saveMovement(form: HTMLFormElement): Promise<void> {
    const fields = new FormData(form);
    await this.save('/movements/' + crypto.randomUUID(), {
      kind: this.movementKind(), date: fields.get('date'), quantity: fields.get('quantity'), amount: fields.get('amount') || null,
    }, 'Activity recorded.');
  }

  async saveAppraisal(form: HTMLFormElement): Promise<void> {
    const fields = new FormData(form);
    await this.save('/appraisal', {
      date: fields.get('date'), unit_value: fields.get('value'), note: fields.get('note'), active: this.appraisalActive(),
    }, 'Appraisal saved.');
  }

  async saveLinks(): Promise<void> {
    await this.save('/links', {
      transaction_id: this.selectedPurchase()?.id ?? null, warranty_id: this.selectedWarranty()?.id ?? null,
    }, 'Asset records linked.');
  }

  async attachFile(input: HTMLInputElement): Promise<void> {
    const file = input.files?.item(0);
    input.value = '';
    if (file) {
      await this.detail.save('PUT', this.path() + '/files/' + crypto.randomUUID(), file, 'File attached.',
        {'X-Daymark-Filename': encodeURIComponent(file.name)});
    }
  }

  confirmFileRemoval(file: EvidenceFile): void {
    this.selectedFile.set(file);
    this.open('remove-file');
  }

  async removeFile(): Promise<void> {
    const file = this.selectedFile();
    if (!file?.id) return;
    this.operationError.set('');
    if (await this.detail.save('DELETE', this.path() + '/files/' + file.id, undefined, 'File removed.')) this.dismiss();
    else this.operationError.set(this.detail.error());
  }

  private async save(suffix: string, body: unknown, message: string): Promise<void> {
    this.operationError.set('');
    if (await this.detail.save('PUT', this.path() + suffix, body, message)) {
      this.dismiss();
      await Promise.all([this.inventory.load(), this.store.refresh()]);
    } else {
      this.operationError.set(this.detail.error());
    }
  }

  async searchLinks(query: string): Promise<void> {
    const request = ++this.searchRevision;
    this.matches.set(null);
    this.operationError.set('');
    this.finding.set(true);
    try {
      const matches = await this.store.api.profile<NonNullable<ReturnType<typeof this.matches>>>(
        this.store.activeId(), 'GET', '/physical-assets/links?query=' + encodeURIComponent(query.trim()));
      if (request === this.searchRevision) this.matches.set(matches);
    } catch (error) {
      if (request === this.searchRevision) this.operationError.set(errorText(error));
    } finally {
      if (request === this.searchRevision) this.finding.set(false);
    }
  }

  async loadOffers(asset: Detail): Promise<void> {
    const path = this.path();
    const profile = this.store.activeId();
    this.loadingOffers.set(true);
    this.offersError.set('');
    try {
      const offers = await this.store.api.profile<DealerPrices>(profile, 'GET',
        `/accounts/${asset.accountId}/manual-holdings/${asset.holding.id}/dealer-offers`);
      if (this.path() === path && this.store.activeId() === profile) this.offers.set(offers);
    } catch (error) {
      if (this.path() === path && this.store.activeId() === profile) this.offersError.set(errorText(error));
    } finally {
      if (this.path() === path && this.store.activeId() === profile) this.loadingOffers.set(false);
    }
  }
}
