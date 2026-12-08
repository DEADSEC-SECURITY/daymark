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
      <div><h1>{{ title() }}</h1>
        @if (context()) { <p class="secondary">{{ context() }}</p> }
      </div>
      <ng-content />
    </header>
  `,
})
export class PageTitle {
  readonly title = input.required<string>();
  readonly context = input('');
}

@Component({
  selector: 'daymark-modal',
  imports: [Icon],
  template: `
    <dialog #box class="modal" [class.modal-sheet]="sheet()" [class.modal-wide]="wide()" [attr.aria-label]="title()" (cancel)="cancel($event)"
      (click)="dismissBackdrop($event)">
      <div class="modal-body">
        <header class="panel-heading">
          <h2>{{ title() }}</h2>
          <button type="button" class="icon-button" aria-label="Close dialog" (click)="dismissed.emit()">
            <svg lucideIcon="x"></svg>
          </button>
        </header>
        <ng-content />
      </div>
    </dialog>
  `,
  styles: `
    .modal-wide { --wide-modal-height: calc(100dvh - 40px); width: min(880px, calc(100vw - 32px));
      max-height: var(--wide-modal-height); overflow: hidden; }
    .modal-wide .modal-body { display: flex; flex-direction: column; max-height: calc(var(--wide-modal-height) - 2px);
      overflow: hidden; padding: 0; }
    .modal-wide .panel-heading { flex: none; align-items: center; margin: 0; padding: 14px 24px; border-bottom: 1px solid var(--line); }
    .modal-wide h2 { font-size: 1.33rem; }
    .modal-wide .panel-heading .icon-button { min-width: 40px; min-height: 40px; }
    @media (max-width: 640px) {
      .modal-wide { --wide-modal-height: calc(100dvh - 20px - env(safe-area-inset-top)); inset: auto 0 0; margin: 0; width: 100%;
        max-width: none; border-radius: 17px 17px 0 0; }
      .modal-wide .panel-heading { padding: 10px 16px; }
    }
  `,
})
export class Modal implements AfterViewInit, OnDestroy {
  readonly title = input.required<string>();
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
