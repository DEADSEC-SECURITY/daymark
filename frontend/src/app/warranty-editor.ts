import { Component, OnDestroy, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { dateLabel, money, type Transaction } from './finance';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { preparePhoto } from './transaction-notes';
import { Modal } from './ui';
import { viewportMatches } from './viewport';
import {
  receiptUrl, warrantyEnd, warrantyFileUrl, type TermUnit, type Warranty, type WarrantyTransaction,
} from './warranty-data';
import { currencyCodes, dateKey, errorText, minor, WorkflowResource } from './workflow-tools';

type Preset = '1' | '2' | '3' | '5' | 'life' | 'custom';
interface PendingFile { id: string; file: File }

const maxDocuments = 10;
const maxPdfSize = 5 * 1024 * 1024;
const termLimits: Record<TermUnit, number> = { day: 36_500, month: 1_200, year: 100 };

@Component({
  selector: 'daymark-warranty-editor',
  imports: [FormSelect, Icon, Modal],
  templateUrl: './warranty-editor.html',
  styleUrl: './warranties.css',
})
export class WarrantyEditor implements OnInit, OnDestroy {
  readonly store = inject(PreviewStore);
  /** The warranty to edit. Leave empty to add one. */
  readonly warranty = input<Warranty | null>(null);
  /** A purchase to start a new warranty from. */
  readonly purchase = input<WarrantyTransaction | null>(null);
  readonly closed = output<void>();
  readonly saved = output<string>();
  readonly removed = output<void>();

  readonly touch = viewportMatches('(pointer: coarse)');
  readonly presets: {id: Preset; label: string}[] = [
    {id: '1', label: '1 year'}, {id: '2', label: '2 years'}, {id: '3', label: '3 years'},
    {id: '5', label: '5 years'}, {id: 'life', label: 'Lifetime'}, {id: 'custom', label: 'Custom'},
  ];
  readonly today = dateKey();
  readonly name = signal('');
  readonly description = signal('');
  readonly model = signal('');
  readonly serial = signal('');
  readonly retailer = signal('');
  readonly purchasedOn = signal(this.today);
  readonly returnBy = signal('');
  readonly price = signal('');
  readonly currency = signal('USD');
  readonly preset = signal<Preset>('1');
  readonly customLength = signal('18');
  readonly customUnit = signal<TermUnit>('month');
  readonly linked = signal<WarrantyTransaction | null>(null);
  readonly photoFile = signal<File | null>(null);
  readonly photoPreview = signal('');
  readonly photoRemoved = signal(false);
  readonly scanAvailable = signal(false);
  readonly scanning = signal(false);
  readonly scanned = signal<{amount: number | null; purchasedOn: string | null} | null>(null);
  readonly scanMessage = signal('');
  readonly pending = signal<PendingFile[]>([]);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly confirmRemove = signal(false);

  readonly picker = signal(false);
  readonly pickerQuery = signal('');
  readonly choice = signal('');
  readonly matches = new WorkflowResource<{rows: Transaction[]}>(this.store, () => '/transactions?' + new URLSearchParams({
    query: this.pickerQuery(), flow: 'spending', limit: '20',
  }));
  private searchTimer: ReturnType<typeof setTimeout> | undefined;
  private id = '';

  readonly term = computed<{length: number | null; unit: TermUnit | null; valid: boolean}>(() => {
    const preset = this.preset();
    if (preset === 'life') return {length: null, unit: null, valid: true};
    if (preset !== 'custom') return {length: Number(preset), unit: 'year', valid: true};
    const length = Number(this.customLength());
    const valid = /^\d{1,5}$/.test(this.customLength().trim()) && length >= 1 && length <= termLimits[this.customUnit()];
    return {length, unit: this.customUnit(), valid};
  });
  readonly coverage = computed(() => {
    const term = this.term();
    if (!term.valid) return '';
    if (!term.unit) return 'Covered for as long as you own it';
    const end = warrantyEnd(this.purchasedOn(), term.length, term.unit);
    return end ? 'Covered until ' + dateLabel(end, true) : '';
  });
  readonly currencies = computed(() => Array.from(new Set([this.currency(), ...currencyCodes])).sort());
  readonly existingPhoto = computed(() => {
    const row = this.warranty();
    return row?.photo && !this.photoRemoved() ? warrantyFileUrl(this.store.activeId(), row.id, row.photo) : '';
  });
  readonly documentCount = computed(() => (this.warranty()?.documents.length ?? 0) + this.pending().length);
  readonly money = money;
  readonly date = dateLabel;

  ngOnInit(): void {
    const row = this.warranty();
    const purchase = row?.transaction ?? this.purchase();
    this.id = row?.id ?? crypto.randomUUID();
    const accountCurrency = this.store.profile().accounts.find(account => /^[A-Z]{3}$/.test(account.currency ?? ''))?.currency;
    this.currency.set(this.store.primaryCurrency() ?? accountCurrency ?? 'USD');
    if (row) {
      this.name.set(row.name);
      this.description.set(row.description);
      this.model.set(row.modelNumber ?? '');
      this.serial.set(row.serialNumber);
      this.retailer.set(row.retailer);
      this.purchasedOn.set(row.purchasedOn);
      this.returnBy.set(row.returnBy ?? '');
      if (row.price !== null && row.currency) {
        this.price.set((row.price / 100).toFixed(2));
        this.currency.set(row.currency);
      }
      if (!row.termUnit) this.preset.set('life');
      else if (row.termUnit === 'year' && [1, 2, 3, 5].includes(row.termLength ?? 0)) this.preset.set(String(row.termLength) as Preset);
      else {
        this.preset.set('custom');
        this.customLength.set(String(row.termLength));
        this.customUnit.set(row.termUnit);
      }
      this.linked.set(row.transaction);
    } else if (purchase) {
      this.useTransaction(purchase);
    }
  }

  ngOnDestroy(): void {
    clearTimeout(this.searchTimer);
    if (this.photoPreview()) URL.revokeObjectURL(this.photoPreview());
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement).value;
  }

  close(): void {
    if (!this.saving()) this.closed.emit();
  }

  receipt(transaction: WarrantyTransaction, photo: string): string {
    return receiptUrl(this.store.activeId(), transaction.id, photo);
  }

  // Linking a purchase.

  openPicker(): void {
    this.choice.set(this.linked()?.id ?? '');
    this.pickerQuery.set(this.linked() ? '' : this.retailer().trim());
    this.picker.set(true);
    void this.matches.load();
  }

  search(event: Event): void {
    const query = this.value(event);
    clearTimeout(this.searchTimer);
    this.searchTimer = setTimeout(() => {
      this.pickerQuery.set(query.trim());
      void this.matches.load();
    }, 250);
  }

  accountName(id: string): string {
    return this.store.profile().accounts.find(account => account.id === id)?.name ?? 'Account';
  }

  link(event: Event): void {
    event.preventDefault();
    const row = this.matches.data()?.rows.find(entry => entry.id === this.choice());
    if (!row) return;
    this.useTransaction({
      id: row.id, date: row.date, merchant: row.merchant, amount: row.amount, currency: row.currency ?? 'USD',
      account: this.accountName(row.accountId), photos: [],
    });
    this.picker.set(false);
  }

  unlink(): void {
    this.linked.set(null);
  }

  private useTransaction(row: WarrantyTransaction): void {
    this.linked.set(row);
    this.purchasedOn.set(row.date);
    this.retailer.set(row.merchant.slice(0, 120));
    this.price.set((Math.abs(row.amount) / 100).toFixed(2));
    if (/^[A-Z]{3}$/.test(row.currency)) this.currency.set(row.currency);
    void this.loadReceipts(row.id);
  }

  private async loadReceipts(id: string): Promise<void> {
    try {
      const details = await this.store.api.profile<{photos: string[]}>(this.store.activeId(), 'GET',
        '/transactions/' + encodeURIComponent(id) + '/details');
      this.linked.update(row => row?.id === id ? {...row, photos: details.photos} : row);
    } catch {
      // The receipts are a preview only; the link itself still saves.
    }
  }

  // Product photo and documents.

  choosePhoto(input: HTMLInputElement): void {
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    if (this.photoPreview()) URL.revokeObjectURL(this.photoPreview());
    this.photoFile.set(file);
    this.photoPreview.set(URL.createObjectURL(file));
    this.photoRemoved.set(false);
    this.error.set('');
    this.scanned.set(null);
    this.scanMessage.set('');
    if (this.store.live) {
      void this.store.api.profile<{available: boolean}>(this.store.activeId(), 'GET', '/receipt-ocr')
        .then(result => this.scanAvailable.set(result.available), () => this.scanAvailable.set(false));
    }
  }

  clearPhoto(): void {
    if (this.photoPreview()) URL.revokeObjectURL(this.photoPreview());
    this.photoFile.set(null);
    this.photoPreview.set('');
    this.photoRemoved.set(true);
    this.scanned.set(null);
    this.scanMessage.set('');
  }

  async scanReceipt(): Promise<void> {
    const file = this.photoFile();
    if (!file || this.scanning() || this.linked()) return;
    const profile = this.store.activeId();
    this.scanning.set(true);
    this.scanned.set(null);
    this.scanMessage.set('');
    try {
      const result = await this.store.api.profile<{amount: number | null; purchasedOn: string | null}>(
        profile, 'POST', '/receipt-ocr', await preparePhoto(file));
      if (this.photoFile() !== file || this.store.activeId() !== profile) return;
      if (result.amount !== null || result.purchasedOn) this.scanned.set(result);
      else this.scanMessage.set('Could not read a total or an unambiguous date.');
    } catch (error) {
      this.scanMessage.set(errorText(error));
    } finally {
      this.scanning.set(false);
    }
  }

  applyReceipt(): void {
    const result = this.scanned();
    if (!result || this.linked()) return;
    if (result.amount !== null) this.price.set((result.amount / 100).toFixed(2));
    if (result.purchasedOn) this.purchasedOn.set(result.purchasedOn);
    this.scanned.set(null);
    this.scanMessage.set('Details filled in. Check the amount, date, and currency before saving.');
  }

  chooseFiles(input: HTMLInputElement): void {
    const files = Array.from(input.files ?? []);
    input.value = '';
    const queue = this.pending().slice();
    const existing = this.warranty()?.documents.length ?? 0;
    const messages: string[] = [];
    for (const file of files) {
      const pdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name);
      if (!pdf && !file.type.startsWith('image/')) messages.push('Choose photos or PDF files.');
      else if (pdf && (file.size <= 0 || file.size > maxPdfSize)) messages.push('Choose PDF files up to 5 MB.');
      else if (existing + queue.length >= maxDocuments) messages.push('A warranty can have up to 10 documents.');
      else queue.push({id: crypto.randomUUID(), file});
    }
    this.pending.set(queue);
    this.error.set([...new Set(messages)].join(' '));
  }

  discard(id: string): void {
    this.pending.update(queue => queue.filter(item => item.id !== id));
  }

  private async upload(file: File, id: string, kind: 'photo' | 'document'): Promise<void> {
    const pdf = kind === 'document' && (file.type === 'application/pdf' || /\.pdf$/i.test(file.name));
    const body = pdf ? file : await preparePhoto(file);
    await this.store.api.profile(this.store.activeId(), 'PUT',
      '/warranties/' + this.id + '/files/' + id + '?kind=' + kind, body,
      {'X-Daymark-Filename': encodeURIComponent(file.name.slice(-150))});
  }

  // Saving and removing.

  async save(event: Event): Promise<void> {
    event.preventDefault();
    if (this.saving() || !this.store.isOwner()) return;
    const term = this.term();
    let price: number | null = null;
    try {
      if (!this.name().trim()) throw new Error('Give the product a name.');
      if (!/^\d{4}-\d{2}-\d{2}$/.test(this.purchasedOn()) || this.purchasedOn() > this.today) {
        throw new Error('Choose a purchase date up to today.');
      }
      if (!term.valid) throw new Error('Enter a warranty length of up to 100 years.');
      if (this.price().trim()) price = minor(this.price().replace(/,/g, ''));
      if (price !== null && price < 0) throw new Error('Enter the price as a positive amount.');
    } catch (error) {
      this.error.set(errorText(error));
      return;
    }
    const profile = this.store.activeId();
    this.saving.set(true);
    this.error.set('');
    try {
      await this.store.api.profile(profile, 'PUT', '/warranties/' + this.id, {
        name: this.name().trim(), description: this.description(), model_number: this.model(), serial_number: this.serial(),
        retailer: this.retailer(), purchased_on: this.purchasedOn(), price, currency: price === null ? null : this.currency(),
        term_length: term.length, term_unit: term.unit, transaction_id: this.linked()?.id ?? null,
        return_by: this.returnBy() || null,
      });
      const row = this.warranty();
      const photo = this.photoFile();
      if (photo) {
        await this.attach(photo, crypto.randomUUID(), 'photo');
        this.photoFile.set(null);
      } else if (row?.photo && this.photoRemoved()) {
        await this.store.api.profile(profile, 'DELETE', '/warranties/' + this.id + '/files/' + row.photo);
      }
      for (const item of this.pending()) {
        await this.attach(item.file, item.id, 'document');
        this.discard(item.id);
      }
      this.saved.emit(this.id);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }

  private async attach(file: File, id: string, kind: 'photo' | 'document'): Promise<void> {
    try {
      await this.upload(file, id, kind);
    } catch (error) {
      throw new Error(`The warranty is saved, but “${file.name}” could not be attached. ${errorText(error)}`);
    }
  }

  async remove(): Promise<void> {
    const row = this.warranty();
    if (!row || this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    try {
      await this.store.api.profile(this.store.activeId(), 'DELETE', '/warranties/' + row.id);
      this.removed.emit();
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
