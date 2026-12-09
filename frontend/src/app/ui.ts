import { AfterViewInit, Component, ElementRef, OnDestroy, input, output, viewChild } from '@angular/core';
import { Icon } from './icon';

@Component({
  selector: 'daymark-brand',
  template: `<img src="/daymark.svg" alt="" width="42" height="25"><span>Daymark</span>`,
  host: { class: 'brand', 'aria-label': 'Daymark' },
})
export class Brand {}

@Component({
  selector: 'daymark-page-title',
  template: `
    <header class="page-title">
      <div>
        <div class="page-title-line"><h1>{{ title() }}</h1>@if (badge()) { <span class="pill notice">{{ badge() }}</span> }</div>
        @if (context()) { <p class="secondary">{{ context() }}</p> }
      </div>
      <ng-content />
    </header>
  `,
})
export class PageTitle {
  readonly title = input.required<string>();
  readonly context = input('');
  readonly badge = input('');
}

@Component({
  selector: 'daymark-modal',
  imports: [Icon],
  template: `
    <dialog #box class="modal" [class.modal-sheet]="sheet()" [class.modal-wide]="wide()" [attr.aria-label]="title()" (cancel)="cancel($event)"
      (click)="dismissBackdrop($event)">
      <div class="modal-frame">
        <header class="modal-heading">
          @if (context()) {
            <div class="modal-heading-copy">
              <h2>{{ title() }}</h2>
              <p class="secondary">{{ context() }}</p>
            </div>
          } @else {
            <h2>{{ title() }}</h2>
          }
          <div class="modal-heading-actions">
            <ng-content select="[modal-header-action]" />
            <button type="button" class="icon-button modal-close" aria-label="Close dialog" (click)="dismissed.emit()">
              <svg lucideIcon="x"></svg>
            </button>
          </div>
        </header>
        <div class="modal-content"><ng-content /></div>
      </div>
    </dialog>
  `,
})
export class Modal implements AfterViewInit, OnDestroy {
  readonly title = input.required<string>();
  readonly context = input('');
  readonly sheet = input(false);
  readonly wide = input(false);
  readonly dismissed = output<void>();
  private readonly box = viewChild.required<ElementRef<HTMLDialogElement>>('box');
  private activeDialog?: HTMLDialogElement;

  ngAfterViewInit(): void {
    this.activeDialog = this.box().nativeElement;
    this.activeDialog.showModal();
  }

  ngOnDestroy(): void {
    if (this.activeDialog?.open) this.activeDialog.close();
  }

  cancel(event: Event): void {
    event.preventDefault();
    this.dismissed.emit();
  }

  dismissBackdrop(event: MouseEvent): void {
    if (event.target === this.box().nativeElement) this.dismissed.emit();
  }
}
