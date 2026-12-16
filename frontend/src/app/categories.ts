import { FormSelect } from './form-select';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { CategoryIconPicker } from './category-icon-picker';
import { CategorySelect, type CategoryChoice } from './category-select';
import { CategorySymbol } from './category-symbol';
import { Icon } from './icon';
import { type Category, type CategoryKind } from './finance';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';

type CategoryAction = 'create' | 'edit' | 'move' | 'delete';

@Component({
  selector: 'daymark-categories',
  imports: [FormSelect, Modal, Icon, CategoryIconPicker, CategorySelect, CategorySymbol, NgTemplateOutlet],
  template: `
    <section class="panel settings-card" aria-labelledby="settings-categories">
      <header class="panel-heading settings-heading">
        <h2 id="settings-categories">Categories</h2>
        <div class="category-actions">
          <button type="button" class="button" (click)="open('create', null, true)">Add group</button>
          <button type="button" class="button primary" (click)="open('create')"><svg lucideIcon="plus"></svg>Add category</button>
        </div>
      </header>
      @for (type of kinds; track type.id) {
        <h3 class="category-kind">{{ type.label }}</h3>
        <ul class="category-tree">
          @for (entry of roots(type.id); track entry.id) {
            <li>
              <div class="category-line">
                @if (entry.group) {
                  <button type="button" class="category-disclosure" [attr.aria-expanded]="expanded().has(entry.id)"
                    [attr.aria-label]="entry.name + ' categories'" (click)="toggle(entry.id)">
                    <svg lucideIcon="chevron-down"></svg>
                    <strong><daymark-category-symbol [category]="entry" />{{ entry.name }}</strong>
                    <span class="secondary">{{ children(entry.id).length + (entry.id === 'other' ? 1 : 0) }}</span>
                  </button>
                } @else {
                  <strong><daymark-category-symbol [category]="entry" />{{ entry.name }}</strong>
                }
                <ng-container [ngTemplateOutlet]="actions" [ngTemplateOutletContext]="{ $implicit: entry }" />
              </div>
              @if (entry.group && expanded().has(entry.id)) {
                <ul>
                  @if (entry.id === 'other') {
                    <li class="category-line"><span class="category-with-icon"><daymark-category-symbol />Uncategorized</span></li>
                  }
                  @for (child of children(entry.id); track child.id) {
                    <li class="category-line">
                      <span class="category-with-icon"><daymark-category-symbol [category]="child" />{{ child.name }}</span>
                      <ng-container [ngTemplateOutlet]="actions" [ngTemplateOutletContext]="{ $implicit: child }" />
                    </li>
                  }
                </ul>
              }
            </li>
          }
          @if (type.id === 'expense' && !hasOther()) {
            <li class="category-line"><span class="category-with-icon"><daymark-category-symbol />Uncategorized</span></li>
          }
        </ul>
      }
      <p class="change-status" role="status">{{ status() }}</p>
    </section>
    <ng-template #actions let-entry>
      <div class="category-actions">
        <button type="button" class="icon-button setting-icon-button" [attr.aria-label]="actionLabel('Edit', entry)"
          [title]="actionLabel('Edit', entry)" (click)="open('edit', entry)"><svg lucideIcon="edit"></svg></button>
        <button type="button" class="icon-button setting-icon-button" [attr.aria-label]="actionLabel('Move', entry)"
          [title]="actionLabel('Move or reorder', entry)" (click)="open('move', entry)"><svg lucideIcon="move"></svg></button>
        <button type="button" class="icon-button setting-icon-button delete-icon" [attr.aria-label]="actionLabel('Delete', entry)"
          [title]="actionLabel('Delete', entry)" (click)="open('delete', entry)"><svg lucideIcon="delete"></svg></button>
      </div>
    </ng-template>

    @if (action() && store.isOwner()) {
      @let entry = selected();
      <daymark-modal [title]="title()" [context]="action() === 'move' && entry ? entry.name : ''" (dismissed)="close()">
        @switch (action()) {
          @case ('move') {
            @if (entry) {
              <form class="form-stack workflow-form" (submit)="move($event, entry)">
                @if (!entry.group) {
                  <label class="workflow-field">Destination group<daymark-select><select (change)="selectDestination($event)">
                    <option value="" [selected]="!destination()">No group</option>
                    @for (group of store.groups(); track group.id) {
                      <option [value]="group.id" [selected]="group.id === destination()">{{ group.name }} · {{ kindLabel(group.kind) }}</option>
                    }
                  </select></daymark-select></label>
                }
                <label class="workflow-field">Position<daymark-select><select (change)="selectPosition($event)">
                  @for (sibling of siblings(); track sibling.id) {
                    <option [value]="sibling.id" [selected]="sibling.id === position()">Before {{ sibling.name }}</option>
                  }
                  <option value="" [selected]="!position()">At the end</option>
                </select></daymark-select></label>
                @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
                <div class="modal-actions">
                  <button class="button" type="button" (click)="close()">Cancel</button>
                  <button class="button primary" type="submit">Save position</button>
                </div>
              </form>
            }
          }
          @case ('delete') {
            @if (entry) {
              <form class="form-stack workflow-form" (submit)="remove($event, entry, replacement.value())">
                @if (children(entry.id).length) {
                  <p><strong>{{ entry.name }}</strong> still has categories in it. Move or delete them before deleting the group.</p>
                } @else if (usage().transactions || usage().rules) {
                  <p><strong>{{ entry.name }}</strong> is used by {{ usage().transactions }} {{ usage().transactions === 1 ? 'transaction' : 'transactions' }} and {{ usage().rules }} {{ usage().rules === 1 ? 'rule' : 'rules' }}.</p>
                } @else {
                  <p><strong>{{ entry.name }}</strong> isn’t used by any transactions or rules.</p>
                }
                <label class="workflow-field" [hidden]="!(usage().transactions || usage().rules)">Replace with
                  <daymark-category-select #replacement label="Replace with" [categories]="replacements()" [choices]="uncategorized" />
                  <small>Choose a replacement to update both. Uncategorized clears the category from those transactions and removes the linked rules.</small></label>
                @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
                <div class="modal-actions">
                  <button class="button" type="button" (click)="close()">Cancel</button>
                  <button class="button danger" type="submit" [disabled]="children(entry.id).length > 0">{{ entry.group ? 'Delete group' : 'Delete category' }}</button>
                </div>
              </form>
            }
          }
          @default {
            <form class="form-stack workflow-form" (submit)="save($event, name.value, type.value)">
              <label class="workflow-field">{{ creatingGroup() || entry?.group ? 'Group name' : 'Category name' }}
                <input #name type="text" [value]="draftName()" (input)="draftName.set(name.value)" maxlength="48" required autocomplete="off" autofocus>
              </label>
              <div class="field-row">
                @if (!entry && !creatingGroup()) {
                  <label class="workflow-field">Group<daymark-select><select (change)="selectDestination($event)">
                    <option value="">No group</option>
                    @for (group of store.groups(); track group.id) {
                      <option [value]="group.id">{{ group.name }} · {{ kindLabel(group.kind) }}</option>
                    }
                  </select></daymark-select></label>
                }
                <label class="workflow-field" [hidden]="entry || destination()">Type<daymark-select><select #type (change)="setDraftKind(type.value)">
                  @for (kind of kinds; track kind.id) { <option [value]="kind.id" [selected]="kind.id === 'expense'">{{ kind.label }}</option> }
                </select></daymark-select></label>
              </div>
              <daymark-category-icon-picker [category]="iconDraft()" (picked)="draftIcon.set($event)" />
              @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
              <div class="modal-actions">
                <button class="button" type="button" (click)="close()">Cancel</button>
                <button class="button primary" type="submit">{{ entry ? 'Save changes' : title() }}</button>
              </div>
            </form>
          }
        }
      </daymark-modal>
    }
  `,
})
export class Categories {
  readonly store = inject(PreviewStore);
  readonly kinds: { id: CategoryKind; label: string }[] = [
    { id: 'income', label: 'Income' }, { id: 'expense', label: 'Expenses' }, { id: 'transfer', label: 'Transfers' },
  ];
  readonly expanded = signal(new Set(['food-dining']));
  readonly action = signal<CategoryAction | null>(null);
  readonly selected = signal<Category | null>(null);
  readonly creatingGroup = signal(false);
  readonly draftName = signal('');
  readonly draftKind = signal<CategoryKind>('expense');
  readonly draftIcon = signal<string | null>(null);
  readonly destination = signal('');
  readonly position = signal('');
  readonly error = signal('');
  readonly status = signal('');
  readonly iconDraft = computed(() => ({
    name: this.draftName(), icon: this.draftIcon(), group: this.selected()?.group ?? this.creatingGroup(),
    kind: this.selected()?.kind ?? this.store.groups().find(group => group.id === this.destination())?.kind ?? this.draftKind(),
  }));
  readonly title = computed(() => {
    const label = this.selected()?.group || this.creatingGroup() ? 'group' : 'category';
    const action = this.action();
    if (action === 'move') return `Move or reorder ${label}`;
    return `${action === 'delete' ? 'Delete' : action === 'edit' ? 'Edit' : 'Add'} ${label}`;
  });
  readonly siblings = computed(() => {
    const entry = this.selected();
    if (!entry) return [];
    const destination = this.destination();
    return (destination ? this.children(destination) : this.roots(entry.kind)).filter((sibling) => sibling.id !== entry.id);
  });
  readonly usage = computed(() => {
    const id = this.selected()?.id;
    const { transactions, rules } = this.store.profile();
    return { transactions: transactions.filter((row) => row.categoryId === id).length,
      rules: rules.filter((rule) => rule.categoryId === id).length };
  });
  readonly uncategorized: CategoryChoice[] = [{value: '', label: 'Uncategorized'}];
  /** Categories that can take over from the one being deleted. */
  readonly replacements = computed(() => {
    const removing = this.selected()?.id;
    return this.store.categoryChoices().filter(option => option.id !== removing);
  });
  readonly hasOther = computed(() => this.store.groups().some((group) => group.id === 'other'));

  roots(kind: CategoryKind): Category[] {
    return this.store.profile().categories.filter((entry) => entry.parentId === null && entry.kind === kind);
  }

  children(id: string): Category[] {
    return this.store.profile().categories.filter((entry) => entry.parentId === id);
  }

  kindLabel(id: CategoryKind): string {
    return this.kinds.find((kind) => kind.id === id)?.label ?? '';
  }

  actionLabel(action: string, entry: Category): string {
    return `${action} ${entry.group ? 'group' : 'category'} ${entry.name}`;
  }

  toggle(id: string): void {
    const open = new Set(this.expanded());
    if (open.has(id)) open.delete(id);
    else open.add(id);
    this.expanded.set(open);
  }

  open(action: CategoryAction, entry: Category | null = null, group = false): void {
    this.error.set('');
    this.status.set('');
    this.selected.set(entry);
    this.creatingGroup.set(group);
    this.draftName.set(entry?.name ?? '');
    this.draftKind.set(entry?.kind ?? 'expense');
    this.draftIcon.set(entry?.icon ?? null);
    this.destination.set(entry?.parentId ?? '');
    const current = entry?.parentId ? this.children(entry.parentId) : entry ? this.roots(entry.kind) : [];
    this.position.set(entry ? current[current.findIndex((sibling) => sibling.id === entry.id) + 1]?.id ?? '' : '');
    this.action.set(action);
  }

  close(): void {
    this.action.set(null);
  }

  selectDestination(event: Event): void {
    this.destination.set((event.target as HTMLSelectElement).value);
    this.position.set('');
  }

  selectPosition(event: Event): void {
    this.position.set((event.target as HTMLSelectElement).value);
  }

  setDraftKind(type: string): void {
    this.draftKind.set(this.kinds.find(choice => choice.id === type)?.id ?? 'expense');
  }

  async save(event: Event, name: string, type: string): Promise<void> {
    event.preventDefault();
    const entry = this.selected();
    const kind = entry?.kind ?? this.kinds.find((choice) => choice.id === type)?.id ?? 'expense';
    const group = entry?.group ?? this.creatingGroup();
    const parent = this.destination();
    const error = await this.store.saveCategory(name, parent || null, kind, group, this.draftIcon(), entry?.id);
    this.finish(error, entry ? (entry.group ? 'Group updated.' : 'Category updated.') : group ? 'Group added.' : 'Category added.', parent);
  }

  async move(event: Event, entry: Category): Promise<void> {
    event.preventDefault();
    const parent = this.destination();
    this.finish(await this.store.moveCategory(entry.id, parent || null, this.position() || null), 'Position saved.', parent);
  }

  async remove(event: Event, entry: Category, replacement: string): Promise<void> {
    event.preventDefault();
    this.finish(await this.store.deleteCategory(entry.id, replacement || null), entry.group ? 'Group deleted.' : 'Category deleted.');
  }

  private finish(error: string, status: string, reveal = ''): void {
    this.error.set(error);
    if (error) return;
    if (reveal && !this.expanded().has(reveal)) this.toggle(reveal);
    this.status.set(status);
    this.close();
  }
}
