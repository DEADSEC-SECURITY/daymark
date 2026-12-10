import { FormSelect } from './form-select';
import { Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { AccountSharing } from './account-sharing';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';

@Component({
  selector: 'daymark-sharing',
  imports: [FormSelect, PageTitle, Modal, Icon, AccountSharing],
  template: `
    <daymark-page-title title="Sharing">
      @if (store.isOwner()) {
        <button class="button primary" type="button" (click)="openGrant()"><svg lucideIcon="plus"></svg>Grant access</button>
      }
    </daymark-page-title>
    @if (message()) { <p class="status-note" role="status">{{ message() }}</p> }
    <div class="sharing-layout">
      <section class="panel share-card" aria-labelledby="share-viewers">
        <header>
          <h2 id="share-viewers">{{ store.isOwner() ? 'People with access to your profile' : 'Current profile access' }}</h2>
          <p class="secondary">Viewers can see balances and transactions. Household editors can also update budgets, savings goals, and transaction categories.</p>
        </header>
        <ul class="share-list">
          @if (store.isOwner()) {
            <li>
              <span class="avatar" aria-hidden="true">{{ store.person().name.charAt(0) }}</span>
              <span class="account-name"><strong>{{ store.person().name }}</strong><small>You</small></span>
              <span class="pill done">Owner</span>
            </li>
            @for (person of store.viewers(); track person.id) {
              <li>
                <span class="avatar" aria-hidden="true">{{ person.initials }}</span>
                <span class="account-name"><strong>{{ person.name }}</strong><small>{{ person.canEdit ? 'Household editor' : 'Viewer' }}</small></span>
                @if (store.live) {
                  <button class="text-action" type="button" [disabled]="busy()" (click)="editRole.set(person)">
                    Change role<span class="sr-only"> for {{ person.name }}</span>
                  </button>
                }
                <button class="text-action danger-action" type="button" (click)="removing.set({id: person.id, name: person.name})">Remove access<span class="sr-only"> for {{ person.name }}</span></button>
              </li>
            }
          } @else {
            <li>
              <span class="avatar" aria-hidden="true">{{ store.profile().initials }}</span>
              <span class="account-name"><strong>{{ store.profile().name }}</strong></span>
              <span class="pill done">Owner</span>
            </li>
            <li>
              <span class="avatar" aria-hidden="true">{{ store.person().name.charAt(0) }}</span>
              <span class="account-name"><strong>{{ store.person().name }}</strong><small>You</small></span>
              <span class="pill">{{ store.canEdit() ? 'Household editor' : 'Viewer' }}</span>
            </li>
          }
        </ul>
      </section>
      <section class="panel share-card" aria-labelledby="share-received">
        <header>
          <h2 id="share-received">Profiles shared with you</h2>
          <p class="secondary">Open one to look at it. Your own profile stays as it is.</p>
        </header>
        <ul class="share-list">
          @for (entry of shared(); track entry.id) {
            <li>
              <span class="avatar" aria-hidden="true">{{ entry.name.charAt(0) }}</span>
              <span class="account-name"><strong>{{ entry.name }}</strong><small>{{ entry.canEdit ? 'Household editor' : 'View only' }}</small></span>
              <button class="button" type="button" (click)="openShared(entry.id)">Open profile<span class="sr-only"> for {{ entry.name }}</span><svg lucideIcon="arrow-right"></svg></button>
            </li>
          } @empty { <li class="empty">Nobody has shared a profile with you yet.</li> }
        </ul>
      </section>
    </div>
    @if (store.live && store.isOwner()) { <daymark-account-sharing /> }
    @if (dialog() && store.isOwner()) {
      <daymark-modal title="Grant profile access" [context]="store.profile().name + ' · Finance profile'" (dismissed)="dialog.set(false)">
        @if (store.live) {
          <form class="form-stack workflow-form" (submit)="grantLive($event, email.value, role.value === 'editor')">
            <label class="workflow-field">Email address<input #email type="email" maxlength="320" required autocomplete="off" placeholder="name@example.com">
              <small>Use the verified email of someone who has already signed in to Daymark.</small></label>
            <label class="workflow-field">Access<daymark-select><select #role>
              <option value="viewer">Viewer</option><option value="editor">Household editor</option>
            </select></daymark-select></label>
            @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
            <div class="modal-actions">
              <button class="button" type="button" (click)="dialog.set(false)">Cancel</button>
              <button class="button primary" type="submit" [disabled]="busy()">Grant access</button>
            </div>
          </form>
        } @else if (store.available().length) {
          <form class="form-stack workflow-form" (submit)="grant($event, viewer.value)">
            <p>This person can view your balances and transactions from their own sign-in. They can’t change anything.</p>
            <label class="workflow-field">Person<daymark-select><select #viewer>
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
    @if (editRole(); as person) {
      <daymark-modal [title]="'Change role for ' + person.name" (dismissed)="!busy() && editRole.set(null)">
        <form class="form-stack" (submit)="$event.preventDefault(); setRole(person.id, newRole.value === 'editor')">
          <label class="workflow-field">Access<daymark-select><select #newRole [value]="person.canEdit ? 'editor' : 'viewer'">
            <option value="viewer">Viewer</option><option value="editor">Household editor</option>
          </select></daymark-select></label>
          @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
          <div class="modal-actions">
            <button class="button" type="button" (click)="editRole.set(null)">Cancel</button>
            <button class="button primary" type="submit" [disabled]="busy()">Save role</button>
          </div>
        </form>
      </daymark-modal>
    }
    @if (removing(); as person) {
      <daymark-modal [title]="'Remove access for ' + person.name + '?'" (dismissed)="removing.set(null)">
        <p>{{ person.name }} will stop seeing your balances and transactions straight away. You can grant access again whenever you like.</p>
        <div class="modal-actions">
          <button class="button" type="button" (click)="removing.set(null)">Keep access</button>
          <button class="button danger" type="button" [disabled]="busy()" (click)="remove(person.id, person.name)">Remove access</button>
        </div>
      </daymark-modal>
    }
  `,
})
export default class Sharing {
  readonly store = inject(PreviewStore);
  private readonly router = inject(Router);
  readonly dialog = signal(false);
  readonly removing = signal<{id: string; name: string} | null>(null);
  readonly editRole = signal<{id: string; name: string; canEdit?: boolean} | null>(null);
  readonly message = signal('');

  readonly error = signal('');
  readonly busy = signal(false);
  readonly shared = computed(() => this.store.profileEntries().filter((entry) => !entry.owner));

  openGrant(): void {
    this.error.set('');
    this.dialog.set(true);
  }

  openShared(id: string): void {
    void this.store.selectProfile(id);
    void this.router.navigate(['/overview']);
  }

  async remove(id: string, name: string): Promise<void> {
    this.busy.set(true);
    try {
      const error = await this.store.revoke(id);
      this.message.set(error || name + '’s access was removed.');
    } finally {
      this.busy.set(false);
      this.removing.set(null);
    }
  }

  async grantLive(event: Event, email: string, canEdit: boolean): Promise<void> {
    event.preventDefault();
    this.error.set('');
    this.busy.set(true);
    try {
      const person = await this.store.grantEmail(email, canEdit);
      this.message.set(person.name + (canEdit ? ' is now a household editor.' : ' can now view your profile.'));
      this.dialog.set(false);
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Could not share the profile.');
    } finally {
      this.busy.set(false);
    }
  }

  async setRole(id: string, canEdit: boolean): Promise<void> {
    this.busy.set(true);
    this.error.set('');
    try {
      await this.store.setViewerRole(id, canEdit);
      this.editRole.set(null);
      this.message.set('Profile role updated.');
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Could not change the profile role.');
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
