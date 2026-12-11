import { TitleCasePipe } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AdminData } from './admin-data';
import { AdminKeyRow, type KeyService } from './admin-keys';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { PreviewStore } from './preview-store';
import { errorText } from './workflow-tools';

@Component({
  selector: 'daymark-admin-bank-connections',
  imports: [AdminKeyRow, FormSelect, Icon, RouterLink, TitleCasePipe],
  styleUrl: './admin-settings.css',
  templateUrl: './admin-bank-connections.html',
})
export default class AdminBankConnectionsPage {
  private readonly data = inject(AdminData);
  private readonly api = inject(LiveApi);
  readonly store = inject(PreviewStore);
  readonly teller = computed(() => this.data.settings()?.integrations.teller);
  readonly tellerEditing = signal(false);
  readonly tellerMode = signal<string | null>(null);
  readonly tellerEnvironment = computed(() => this.tellerMode() ?? this.teller()?.environment ?? 'sandbox');
  readonly tellerBusy = signal(false);
  readonly tellerError = signal('');
  readonly tellerNote = signal('');

  readonly plaid = computed<KeyService>(() => {
    const settings = this.data.settings()?.integrations.plaid;
    const session = this.api.session();
    const configured = settings ? !!(settings.clientIdSource && settings.secretSource) : session?.plaidConfigured === true;
    const production = (settings?.environment ?? session?.plaidEnvironment) === 'production';
    return {
      id: 'plaid', name: 'Plaid', use: 'Bank connections', icon: 'accounts',
      about: production ? 'Links real institutions.' : 'Links Plaid’s test banks with synthetic balances and transactions.',
      source: configured ? settings?.secretSource ?? 'server' : null,
      env: ['DAYMARK_PLAID_CLIENT_ID', 'DAYMARK_PLAID_SECRET'],
      missing: 'People can’t link a bank until the keys are set.',
      status: !configured ? undefined : {label: production ? 'Production' : 'Sandbox', ok: production},
      manage: {
        endpoint: '/api/admin/integrations/plaid', keyLabel: 'Plaid secret', secretField: 'secret',
        extra: {name: 'clientId', label: 'Plaid client ID', type: 'text'},
        saveHint: 'Use the credentials for the Plaid environment shown here. Existing connections need credentials from the same Plaid team.',
        saved: 'Plaid credentials saved.', canReset: settings?.secretSource === 'daymark',
        resetField: 'useServerSettings',
      },
    };
  });

  editTeller(open: boolean): void {
    this.tellerEditing.set(open);
    this.tellerMode.set(null);
    this.tellerError.set('');
    this.tellerNote.set('');
  }

  async saveTeller(form: HTMLFormElement): Promise<void> {
    const fields = new FormData(form);
    await this.updateTeller('PUT', Object.fromEntries(fields));
    form.querySelectorAll('textarea').forEach(field => field.value = '');
  }

  async resetTeller(): Promise<void> { await this.updateTeller('DELETE'); }

  private async updateTeller(method: 'PUT' | 'DELETE', body?: object): Promise<void> {
    if (this.tellerBusy()) return;
    this.tellerBusy.set(true);
    this.tellerError.set('');
    this.tellerNote.set('');
    try {
      await this.api.request(method, '/api/admin/teller', body);
      await this.data.load();
      this.editTeller(false);
      this.tellerNote.set(method === 'PUT' ? 'Teller application saved.' : 'Using server settings.');
    } catch (error) { this.tellerError.set(errorText(error)); }
    finally { this.tellerBusy.set(false); }
  }
}
