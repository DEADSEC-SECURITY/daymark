import { FormSelect } from './form-select';
import { Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';

@Component({
  selector: 'daymark-sharing',
  imports: [FormSelect, PageTitle, Modal, Icon],
  template: `
    <daymark-page-title title="Sharing" context="Manage who can view your finance profile.">
      @if (store.isOwner()) {
        <button class="button soft-primary" type="button" (click)="dialog.set(true)"><svg lucideIcon="plus"></svg>Grant access</button>
      }
    </daymark-page-title>
    <section class="panel settings-panel">
      <h2>{{ store.isOwner() ? 'People who can view your profile' : 'Current profile access' }}</h2>
      <div class="table-frame">
        <table class="data-table sharing-table" [attr.aria-label]="store.isOwner() ? 'People who can view your profile' : 'Current profile access'">
          <thead><tr><th scope="col">Person</th><th scope="col">Access</th><th scope="col" class="table-actions"><span class="sr-only">Action</span></th></tr></thead>
          <tbody>
            @if (store.isOwner()) {
              <tr><td><div class="person"><span class="avatar" aria-hidden="true">{{ store.person().name.charAt(0) }}</span><span><strong>{{ store.person().name }}</strong><small>You</small></span></div></td><td>Owner</td><td></td></tr>
              @for (person of store.viewers(); track person.id) {
                <tr><td><div class="person"><span class="avatar" aria-hidden="true">{{ person.initials }}</span><strong>{{ person.name }}</strong></div></td>
                  <td>Viewer</td><td class="table-actions"><button class="text-action" type="button" (click)="remove(person.id, person.name)">Remove access<span class="sr-only"> for {{ person.name }}</span></button></td></tr>
              }
            } @else {
              <tr><td><div class="person"><span class="avatar" aria-hidden="true">{{ store.profile().initials }}</span><strong>{{ store.profile().name }}</strong></div></td><td>Owner</td><td></td></tr>
              <tr><td><div class="person"><span class="avatar" aria-hidden="true">{{ store.person().name.charAt(0) }}</span><span><strong>{{ store.person().name }}</strong><small>You</small></span></div></td><td>Viewer</td><td></td></tr>
            }
          </tbody>
        </table>
      </div>
      <p class="settings-caption">Viewers can see balances and transactions.</p>
    </section>
    <section class="panel settings-panel">
      <h2>Profiles shared with you</h2>
      <div class="table-frame">
        <table class="data-table sharing-table" aria-label="Profiles shared with you">
          <thead><tr><th scope="col">Person</th><th scope="col">Access</th><th scope="col" class="table-actions"><span class="sr-only">Action</span></th></tr></thead>
          <tbody>
            @for (entry of shared(); track entry.id) {
              <tr><td><div class="person"><span class="avatar" aria-hidden="true">{{ entry.name.charAt(0) }}</span><strong>{{ entry.name }}</strong></div></td>
                <td>View only</td><td class="table-actions"><button class="text-action" type="button" (click)="openShared(entry.id)">Open profile<span class="sr-only"> for {{ entry.name }}</span></button></td></tr>
            } @empty { <tr><td colspan="3">Nobody has shared a profile with you yet.</td></tr> }
          </tbody>
        </table>
      </div>
    </section>
    @if (message()) { <p class="status-note" role="status">{{ message() }}</p> }
    @if (dialog() && store.isOwner()) {
      <daymark-modal title="Grant view access" (dismissed)="dialog.set(false)">
        @if (store.live) {
          <form class="form-stack" (submit)="grantLive($event, email.value)">
            <label>Email address<input #email type="email" maxlength="320" required autocomplete="off"></label>
            <p class="secondary">Use the verified email of someone who has already signed in to Daymark.</p>
            @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
            <div class="modal-actions">
              <button class="button" type="button" (click)="dialog.set(false)">Cancel</button>
              <button class="button primary" type="submit" [disabled]="busy()">Grant view access</button>
            </div>
          </form>
        } @else if (store.available().length) {
          <p class="secondary">This person can view your balances and transactions from their own sign-in.</p>
          <form class="form-stack" (submit)="grant($event, viewer.value)">
            <label>Person<daymark-select><select #viewer>
              @for (person of store.available(); track person.id) { <option [value]="person.id">{{ person.name }}</option> }
            </select></daymark-select></label>
            <div class="modal-actions">
              <button class="button" type="button" (click)="dialog.set(false)">Cancel</button>
              <button class="button primary" type="submit">Grant view access</button>
            </div>
          </form>
        } @else {
          <p class="secondary">Everyone in the sample directory already has access.</p>
        }
      </daymark-modal>
    }
  `,
})
export default class Sharing {
  readonly store = inject(PreviewStore);
  private readonly router = inject(Router);
  readonly dialog = signal(false);
  readonly message = signal('');

  readonly error = signal('');
  readonly busy = signal(false);
  readonly shared = computed(() => this.store.profileEntries().filter((entry) => !entry.owner));

  openShared(id: string): void {
    void this.store.selectProfile(id);
    void this.router.navigate(['/overview']);
  }

  async remove(id: string, name: string): Promise<void> {
    const error = await this.store.revoke(id);
    this.message.set(error || name + '’s access was removed.');
  }

  async grantLive(event: Event, email: string): Promise<void> {
    event.preventDefault();
    this.error.set('');
    this.busy.set(true);
    try {
      const person = await this.store.grantEmail(email);
      this.message.set(person.name + ' can now view your profile.');
      this.dialog.set(false);
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Could not share the profile.');
    } finally {
      this.busy.set(false);
    }
  }

  grant(event: Event, id: string): void {
    event.preventDefault();
    const person = this.store.available().find((entry) => entry.id === id);
    if (!person) return;
    this.store.grant(person.id);
    this.message.set(person.name + ' can now view your profile.');
    this.dialog.set(false);
  }
}
