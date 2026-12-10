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
  claimStep, claimSteps, coverageShare, receiptUrl, termLabel, timeLeft, warrantyFileUrl, warrantyState,
  type Warranty, type WarrantyDocument, type WarrantyState,
} from './warranty-data';
import { WarrantyEditor } from './warranty-editor';
import { dateKey, errorText, WorkflowResource } from './workflow-tools';

type Filter = 'all' | WarrantyState | 'claims';
type ClaimStep = ReturnType<typeof claimStep>;
interface Row extends Warranty { state: WarrantyState; left: string; share: number; files: number; claim: ClaimStep }

const claimDay = new Intl.DateTimeFormat('en-US', {month: 'short', day: 'numeric', year: 'numeric'});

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
  /** The fact that was just copied, such as "Serial number". */
  readonly copied = signal('');
  readonly filters: {id: Filter; label: string}[] = [
    {id: 'all', label: 'All'}, {id: 'active', label: 'Active'}, {id: 'ending', label: 'Ending soon'}, {id: 'expired', label: 'Expired'},
    {id: 'claims', label: 'Open claims'},
  ];
  /** A later claim step the owner opened to choose from, before anything is saved. */
  readonly claimView = signal<number | null>(null);
  /** A claim's path, left to right. Each step holds the statuses that belong to it. */
  readonly claimPath = [{step: 1, label: 'Reported'}, {step: 2, label: 'Waiting for'}, {step: 3, label: 'Outcome'}]
    .map(column => ({...column, options: claimSteps.filter(option => option.step === column.step)}));
  readonly stateLabels: Record<string, string> = {active: 'Active', ending: 'Ending soon', expired: 'Expired'};
  readonly date = (value: string) => dateLabel(value, true);
  readonly money = money;

  readonly rows = computed<Row[]>(() => (this.resource.data() ?? []).map(row => ({
    ...row, state: warrantyState(row, this.today), left: timeLeft(row, this.today), share: coverageShare(row, this.today),
    files: row.documents.length + (row.transaction?.photos.length ?? 0), claim: claimStep(row.claimStatus),
  })));
  readonly counts = computed(() => {
    const rows = this.rows();
    const expired = rows.filter(row => row.state === 'expired').length;
    return {all: rows.length, active: rows.length - expired, ending: rows.filter(row => row.state === 'ending').length, expired,
      claims: rows.filter(row => row.claim.stage === 'open').length};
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
      const shown = filter === 'all' || (filter === 'active' ? row.state !== 'expired'
        : filter === 'claims' ? row.claim.stage === 'open' : row.state === filter);
      if (!shown) return false;
      const text = [row.name, row.retailer, row.modelNumber, row.serialNumber, row.description].join(' ').toLowerCase();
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
        this.claimView.set(null);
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

  async copy(fact: string, value: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(value);
      this.copied.set(fact);
      setTimeout(() => this.copied.set(''), 2000);
    } catch {
      this.detailError.set('Could not copy the ' + fact.toLowerCase() + '.');
    }
  }

  claimChanged(value: string): string {
    return claimDay.format(new Date(value));
  }

  /** The step whose choices are showing: the one being looked at, or else the one the claim is on. */
  viewedStep(row: Row): number {
    return this.claimView() ?? row.claim.step;
  }

  pickStep(row: Row, step: number): void {
    if (step === 1) {
      // "Reported" has a single status, so choosing the step sets it.
      this.claimView.set(null);
      void this.setClaim(row, 'filed');
    } else {
      this.claimView.set(step === row.claim.step ? null : step);
    }
  }

  claimNote(row: Row): string {
    const viewed = this.viewedStep(row);
    if (viewed !== row.claim.step) return viewed === 2 ? 'What are you waiting for?' : 'How did it end?';
    const next = row.claim.step === 1 ? ' Select the next step when it moves on.' : '';
    const changed = row.claimUpdatedAt ? ' Changed ' + this.claimChanged(row.claimUpdatedAt) + '.' : '';
    return row.claim.hint + next + changed;
  }

  async setClaim(row: Warranty, status: string): Promise<void> {
    if (row.claimStatus === status) {
      this.claimView.set(null);
      return;
    }
    this.detailError.set('');
    if (await this.resource.save('PUT', '/warranties/' + row.id + '/claim', {status}, '')) this.claimView.set(null);
    else this.detailError.set(this.resource.error() || 'Could not change the claim status.');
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
