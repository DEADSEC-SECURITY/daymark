import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { dateLabel, money } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { preparePhoto } from './transaction-notes';
import { Modal, PageTitle } from './ui';
import {
  coverageShare, receiptUrl, termLabel, timeLeft, warrantyFileUrl, warrantyState,
  type Warranty, type WarrantyDocument, type WarrantyState,
} from './warranty-data';
import { WarrantyEditor } from './warranty-editor';
import { dateKey, errorText, WorkflowResource } from './workflow-tools';

type Filter = 'all' | WarrantyState;
interface Row extends Warranty { state: WarrantyState; left: string; share: number; files: number }

const maxDocuments = 10;
const maxPdfSize = 5 * 1024 * 1024;

@Component({
  selector: 'daymark-warranties',
  imports: [Icon, Modal, NgTemplateOutlet, PageTitle, RouterLink, WarrantyEditor],
  templateUrl: './warranties.html',
  styleUrl: './warranties.css',
})
export default class Warranties {
  readonly store = inject(PreviewStore);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly params = toSignal(this.route.queryParamMap, {initialValue: this.route.snapshot.queryParamMap});
  readonly resource = new WorkflowResource<Warranty[]>(this.store, () => '/warranties');
  readonly today = dateKey();
  readonly filter = signal<Filter>('all');
  readonly query = signal('');
  readonly selected = signal('');
  readonly editor = signal<Warranty | 'new' | null>(null);
  readonly confirmRemove = signal(false);
  readonly fileToRemove = signal('');
  readonly attaching = signal(false);
  readonly detailError = signal('');
  readonly copied = signal(false);
  readonly filters: {id: Filter; label: string}[] = [
    {id: 'all', label: 'All'}, {id: 'active', label: 'Active'}, {id: 'ending', label: 'Ending soon'}, {id: 'expired', label: 'Expired'},
  ];
  readonly stateLabels: Record<string, string> = {active: 'Active', ending: 'Ending soon', expired: 'Expired'};
  readonly date = (value: string) => dateLabel(value, true);
  readonly money = money;

  readonly rows = computed<Row[]>(() => (this.resource.data() ?? []).map(row => ({
    ...row, state: warrantyState(row, this.today), left: timeLeft(row, this.today), share: coverageShare(row, this.today),
    files: row.documents.length + (row.transaction?.photos.length ?? 0),
  })));
  readonly counts = computed(() => {
    const rows = this.rows();
    const expired = rows.filter(row => row.state === 'expired').length;
    return {all: rows.length, active: rows.length - expired, ending: rows.filter(row => row.state === 'ending').length, expired};
  });
  readonly next = computed(() => this.rows().filter(row => row.state === 'ending')
    .sort((a, b) => a.expiresOn!.localeCompare(b.expiresOn!))[0] ?? null);
  readonly covered = computed(() => {
    const totals = new Map<string, number>();
    for (const row of this.rows()) {
      if (row.state !== 'expired' && row.price !== null && row.currency) {
        totals.set(row.currency, (totals.get(row.currency) ?? 0) + row.price);
      }
    }
    return Array.from(totals, ([currency, amount]) => money(amount, false, currency)).join(' · ');
  });
  private readonly matching = computed(() => {
    const words = this.query().toLowerCase().split(/\s+/).filter(Boolean);
    const filter = this.filter();
    return this.rows().filter(row => {
      // "Active" includes warranties that are ending soon: they are still in force.
      if (filter === 'active' ? row.state === 'expired' : filter !== 'all' && row.state !== filter) return false;
      const text = [row.name, row.retailer, row.serialNumber, row.description].join(' ').toLowerCase();
      return words.every(word => text.includes(word));
    });
  });
  readonly current = computed(() => this.matching().filter(row => row.state !== 'expired')
    .sort((a, b) => (a.expiresOn ?? '9999').localeCompare(b.expiresOn ?? '9999') || a.name.localeCompare(b.name)));
  readonly expired = computed(() => this.matching().filter(row => row.state === 'expired')
    .sort((a, b) => b.expiresOn!.localeCompare(a.expiresOn!)));
  readonly detail = computed(() => this.rows().find(row => row.id === this.selected()) ?? null);

  constructor() {
    effect(() => {
      this.store.activeId();
      const owner = this.store.isOwner();
      untracked(() => {
        this.editor.set(null);
        this.resource.status.set('');
        if (owner) void this.resource.load();
      });
    });
    effect(() => {
      // Deep links from a transaction: /warranties?warranty=<id>
      const id = this.params().get('warranty') ?? '';
      untracked(() => {
        this.selected.set(id);
        this.confirmRemove.set(false);
        this.fileToRemove.set('');
        this.detailError.set('');
      });
    });
  }

  open(id: string): void {
    void this.router.navigate([], {relativeTo: this.route, queryParams: {warranty: id || null}, queryParamsHandling: 'merge'});
  }

  figure(row: Warranty): string {
    return row.price !== null && row.currency ? money(row.price, false, row.currency) : '';
  }

  summary(row: Warranty): string {
    return [row.retailer, 'Bought ' + this.date(row.purchasedOn), this.figure(row)].filter(Boolean).join(' · ');
  }

  coverageText(row: Row): string {
    if (!row.expiresOn) return 'Lifetime warranty';
    return termLabel(row) + (row.state === 'expired' ? ' · ended ' : ' · ends ') + this.date(row.expiresOn);
  }

  period(row: Row): string {
    return row.expiresOn ? termLabel(row) + ' · ' + this.date(row.purchasedOn) + ' to ' + this.date(row.expiresOn)
      : 'Lifetime warranty · since ' + this.date(row.purchasedOn);
  }

  photo(row: Warranty): string {
    return row.photo ? warrantyFileUrl(this.store.activeId(), row.id, row.photo) : '';
  }

  fileLink(row: Warranty, document: WarrantyDocument): string {
    return warrantyFileUrl(this.store.activeId(), row.id, document.id);
  }

  receipt(row: Warranty, photo: string): string {
    return receiptUrl(this.store.activeId(), row.transaction!.id, photo);
  }

  async copySerial(value: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(value);
      this.copied.set(true);
      setTimeout(() => this.copied.set(false), 2000);
    } catch {
      this.detailError.set('Could not copy the serial number.');
    }
  }

  edit(row: Warranty): void {
    this.editor.set(row);
  }

  async editorSaved(message: string): Promise<void> {
    this.editor.set(null);
    this.resource.status.set(message);
    await this.resource.load();
  }

  async editorClosed(): Promise<void> {
    this.editor.set(null);
    // A save can succeed while an attachment fails, so pick up whatever was stored.
    await this.resource.load();
  }

  async removed(): Promise<void> {
    this.editor.set(null);
    this.open('');
    this.resource.status.set('Warranty removed.');
    await this.resource.load();
  }

  async remove(row: Warranty): Promise<void> {
    if (await this.resource.save('DELETE', '/warranties/' + row.id, undefined, 'Warranty removed.')) this.open('');
    else this.detailError.set(this.resource.error());
  }

  async attach(row: Warranty, input: HTMLInputElement): Promise<void> {
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (!files.length || this.attaching()) return;
    const profile = this.store.activeId();
    this.attaching.set(true);
    this.detailError.set('');
    let count = row.documents.length;
    try {
      for (const file of files) {
        const pdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name);
        if (!pdf && !file.type.startsWith('image/')) throw new Error('Choose photos or PDF files.');
        if (pdf && (file.size <= 0 || file.size > maxPdfSize)) throw new Error('Choose PDF files up to 5 MB.');
        if (count >= maxDocuments) throw new Error('A warranty can have up to 10 documents.');
        await this.store.api.profile(profile, 'PUT', '/warranties/' + row.id + '/files/' + crypto.randomUUID(),
          pdf ? file : await preparePhoto(file), {'X-Daymark-Filename': encodeURIComponent(file.name.slice(-150))});
        count++;
      }
    } catch (error) {
      this.detailError.set(errorText(error));
    } finally {
      this.attaching.set(false);
      await this.resource.load();
    }
  }

  async removeFile(row: Warranty, document: WarrantyDocument): Promise<void> {
    this.detailError.set('');
    if (await this.resource.save('DELETE', '/warranties/' + row.id + '/files/' + document.id, undefined, '')) this.fileToRemove.set('');
    else this.detailError.set(this.resource.error());
  }
}
