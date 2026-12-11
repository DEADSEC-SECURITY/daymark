import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AdminData } from './admin-data';
import { AdminKeyRow, type KeyService } from './admin-keys';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { PreviewStore } from './preview-store';

@Component({
  selector: 'daymark-admin-bank-connections',
  imports: [AdminKeyRow, Icon, RouterLink],
  styleUrl: './admin-settings.css',
  templateUrl: './admin-bank-connections.html',
})
export default class AdminBankConnectionsPage {
  private readonly data = inject(AdminData);
  private readonly api = inject(LiveApi);
  readonly store = inject(PreviewStore);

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
}
