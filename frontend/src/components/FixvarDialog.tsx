import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import type { Fixvar, Scope, Transaction } from '@/lib/api';

function scopeLabel(scope: Scope, hasRule: boolean) {
  if (scope === 'single') {
    return 'fixvar.change.single' as const;
  }
  if (scope === 'future') {
    return hasRule ? ('fixvar.change.future' as const) : ('fixvar.change.futureNew' as const);
  }
  return hasRule ? ('fixvar.change.all' as const) : ('fixvar.change.allNew' as const);
}

type Props = {
  transaction: Transaction | null;
  pending: boolean;
  onChange: (value: Fixvar, scope: Scope) => void;
  onClose: () => void;
};

/**
 * Changes fixed/variable of one transaction: for this one alone, or as rule of its counterparty
 * for future transactions only or for past ones as well.
 */
export function FixvarDialog({ transaction, pending, onChange, onClose }: Props) {
  const { t } = useTranslation();
  const [value, setValue] = useState<Fixvar>(
    transaction?.fixvar === 'fixed' ? 'variable' : 'fixed',
  );
  const hasRule = transaction?.rule_id != null;

  return (
    <Dialog
      open={transaction !== null}
      onOpenChange={(open) => {
        if (!open) {
          onClose();
        }
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {t('fixvar.change.title', { name: transaction?.counterparty_name })}
          </DialogTitle>
          <DialogDescription>
            {hasRule ? t('fixvar.change.hasRule') : t('fixvar.change.noRule')}
          </DialogDescription>
        </DialogHeader>
        <div role="group" aria-label={t('fixvar.label')} className="flex gap-2">
          {(['fixed', 'variable'] as const).map((option) => (
            <Button
              key={option}
              type="button"
              variant={value === option ? 'default' : 'outline'}
              aria-pressed={value === option}
              onClick={() => {
                setValue(option);
              }}
            >
              {t(`fixvar.${option}`)}
            </Button>
          ))}
        </div>
        <DialogFooter className="flex-col gap-2 sm:flex-col">
          {(['single', 'future', 'all'] as const).map((scope) => (
            <Button
              key={scope}
              type="button"
              variant={scope === 'single' ? 'outline' : 'default'}
              disabled={pending}
              onClick={() => {
                onChange(value, scope);
              }}
            >
              {t(scopeLabel(scope, hasRule))}
            </Button>
          ))}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
