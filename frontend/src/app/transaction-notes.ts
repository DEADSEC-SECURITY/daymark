import { Component, effect, inject, input, signal } from '@angular/core';
import { Icon } from './icon';
import { LiveApi } from './live-api';

interface Details { note: string | null; photos: string[] }

@Component({
  selector: 'daymark-transaction-notes',
  imports: [Icon],
  template: `
    <section class="transaction-notes" aria-label="Private notes and receipts">
      <h3>Notes &amp; receipts</h3>
      @if (details(); as entry) {
        @if (editing()) {
          <form class="form-stack" data-defer-pwa-update (submit)="$event.preventDefault(); saveNote(noteText.value)">
            <label for="transaction-note">Note</label>
            <textarea id="transaction-note" #noteText rows="3" maxlength="4000" [value]="entry.note ?? ''"></textarea>
            <div class="inline-actions">
              <button type="submit" class="button primary" [disabled]="busy()">Save note</button>
              <button type="button" class="button" (click)="editing.set(false)" [disabled]="busy()">Cancel</button>
            </div>
          </form>
        } @else if (entry.note) {
          <p class="transaction-note-text">{{ entry.note }}</p>
        }
        @if (entry.photos.length) {
          <ul class="receipt-photos">
            @for (id of entry.photos; track id; let number = $index) {
              <li>
                <a [href]="photoUrl(id)" target="_blank" rel="noopener" [attr.aria-label]="'Open receipt ' + (number + 1)">
                  <img [src]="photoUrl(id)" alt="" loading="lazy">
                </a>
                @if (removing() === id) {
                  <div class="receipt-confirm">
                    <button type="button" class="text-action" (click)="removePhoto(id)" [disabled]="busy()">Remove</button>
                    <button type="button" class="text-action" (click)="removing.set(null)" [disabled]="busy()">Cancel</button>
                  </div>
                } @else {
                  <button type="button" class="icon-button" [attr.aria-label]="'Remove receipt ' + (number + 1)"
                    (click)="removing.set(id)" [disabled]="busy()"><svg lucideIcon="delete"></svg></button>
                }
              </li>
            }
          </ul>
        }
        @if (!editing() || entry.photos.length < 5) {
          <div class="detail-actions">
            @if (!editing()) {
              <button type="button" class="button" (click)="editing.set(true)" [disabled]="busy()">
                <svg lucideIcon="edit"></svg>{{ entry.note ? 'Edit note' : 'Add note' }}
              </button>
            }
            @if (entry.photos.length < 5) {
              <input #photo class="sr-only" type="file" tabindex="-1" accept="image/jpeg,image/png,image/webp"
                aria-label="Choose a receipt photo" (change)="upload(photo)">
              <button type="button" class="button" (click)="photo.click()" [disabled]="busy()"><svg lucideIcon="plus"></svg>Add photo</button>
            }
          </div>
        }
      } @else if (!error()) {
        <p class="secondary" role="status">Loading notes and receipts…</p>
      } @else {
        <button type="button" class="button" (click)="load(path())">Retry</button>
      }
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
    </section>
  `,
})
export class TransactionNotes {
  private readonly api = inject(LiveApi);
  readonly profileId = input.required<string>();
  readonly transactionId = input.required<string>();
  readonly details = signal<Details | null>(null);
  readonly editing = signal(false);
  readonly removing = signal<string | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  private generation = 0;

  constructor() {
    effect(() => {
      const path = this.path();
      this.details.set(null);
      this.editing.set(false);
      this.removing.set(null);
      this.busy.set(false);
      void this.load(path);
    });
  }

  path(): string {
    return '/api/profiles/' + encodeURIComponent(this.profileId()) +
      '/transactions/' + encodeURIComponent(this.transactionId());
  }

  photoUrl(id: string): string { return this.path() + '/photos/' + encodeURIComponent(id) + '?ngsw-bypass=true'; }

  async load(path: string): Promise<void> {
    const request = ++this.generation;
    this.error.set('');
    try {
      const entry = await this.api.request<Details>('GET', path + '/details');
      if (request === this.generation && path === this.path()) this.details.set(entry);
    } catch (error) {
      if (request === this.generation && path === this.path()) this.showError(error);
    }
  }

  async saveNote(value: string): Promise<void> {
    const saved = await this.write(async path => {
      const {note} = await this.api.request<{note: string | null}>('PUT', path + '/note', { note: value });
      return entry => ({ ...entry, note });
    });
    if (saved) this.editing.set(false);
  }

  async upload(input: HTMLInputElement): Promise<void> {
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    await this.write(async path => {
      const image = await preparePhoto(file);
      const {id} = await this.api.request<{id: string}>('POST', path + '/photos', image);
      return entry => ({ ...entry, photos: [...entry.photos, id] });
    });
  }

  async removePhoto(id: string): Promise<void> {
    const removed = await this.write(async path => {
      await this.api.request('DELETE', path + '/photos/' + encodeURIComponent(id));
      return entry => ({ ...entry, photos: entry.photos.filter(photo => photo !== id) });
    });
    if (removed && this.removing() === id) this.removing.set(null);
  }

  private async write(change: (path: string) => Promise<(entry: Details) => Details>): Promise<boolean> {
    const path = this.path();
    const request = this.generation;
    if (this.busy()) return false;
    this.error.set('');
    this.busy.set(true);
    try {
      const apply = await change(path);
      if (request !== this.generation || path !== this.path()) return false;
      this.details.update(entry => entry && apply(entry));
      return true;
    } catch (error) {
      if (request === this.generation && path === this.path()) this.showError(error);
      return false;
    } finally {
      if (request === this.generation && path === this.path()) this.busy.set(false);
    }
  }

  private showError(error: unknown): void {
    this.error.set(error instanceof Error ? error.message : 'Unable to save transaction details.');
  }
}

export async function preparePhoto(file: File): Promise<Blob> {
  if (file.size > 25 * 1024 * 1024) throw new Error('Choose an image under 25 MB.');
  const image = await createImageBitmap(file).catch(() => { throw new Error('Choose a JPEG, PNG, or WebP photo.'); });
  const canvas = document.createElement('canvas');
  try {
    const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    const context = canvas.getContext('2d', { alpha: false });
    if (!context) throw new Error('This browser could not prepare the photo.');
    context.fillStyle = '#fff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    for (const quality of [.85, .68, .48]) {
      const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', quality));
      if (blob && blob.size <= 1024 * 1024) return blob;
    }
    throw new Error('This photo is too large. Choose a smaller image.');
  } finally {
    image.close();
  }
}
