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
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { Fixvar, Rule } from '@/lib/api';
import { formatIban } from '@/lib/format';
import { useDeleteRule, useRules, useUpdateRule } from '@/lib/queries';

/** All rules of the account; they decide fixed or variable for future transactions. */
export function RulesPage({ accountId }: { accountId: string }) {
  const { t } = useTranslation();
  const rules = useRules(accountId);
  const remove = useDeleteRule();
  const [editing, setEditing] = useState<Rule | null>(null);

  if (!rules.data) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>;
  }

  return (
    <div className="flex flex-col gap-4">
      <h2 className="text-lg font-semibold">{t('rules.title')}</h2>
      <p className="text-sm text-muted-foreground">{t('rules.description')}</p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t('transactions.counterparty')}</TableHead>
            <TableHead>{t('rules.matches')}</TableHead>
            <TableHead>{t('fixvar.label')}</TableHead>
            <TableHead className="text-right">{t('rules.transactions')}</TableHead>
            <TableHead>
              <span className="sr-only">{t('rules.actions')}</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rules.data.map((rule) => (
            <TableRow key={rule.id} data-testid="rule-row">
              <TableCell className="font-medium">{rule.counterparty_name}</TableCell>
              <TableCell className="text-sm text-muted-foreground">
                {[
                  t(`direction.${rule.direction}`),
                  rule.match_creditor_id && t('rules.creditor', { value: rule.match_creditor_id }),
                  rule.match_iban && t('rules.iban', { value: formatIban(rule.match_iban) }),
                  t('rules.name', { value: rule.match_name }),
                  rule.match_purpose_keyword &&
                    t('rules.keyword', { value: rule.match_purpose_keyword }),
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </TableCell>
              <TableCell>{t(`fixvar.${rule.value}`)}</TableCell>
              <TableCell className="text-right tabular-nums">{rule.transaction_count}</TableCell>
              <TableCell className="flex justify-end gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setEditing(rule);
                  }}
                >
                  {t('rules.edit')}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={remove.isPending}
                  onClick={() => {
                    remove.mutate(rule.id);
                  }}
                >
                  {t('rules.delete')}
                </Button>
              </TableCell>
            </TableRow>
          ))}
          {rules.data.length === 0 && (
            <TableRow>
              <TableCell colSpan={5} className="text-muted-foreground">
                {t('rules.none')}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
      {editing && (
        <RuleDialog
          key={editing.id}
          rule={editing}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
    </div>
  );
}

function RuleDialog({ rule, onClose }: { rule: Rule; onClose: () => void }) {
  const { t } = useTranslation();
  const update = useUpdateRule();
  const [value, setValue] = useState<Fixvar>(rule.value);
  const [keyword, setKeyword] = useState(rule.match_purpose_keyword ?? '');

  const save = (scope: 'future' | 'all') => {
    update.mutate(
      { id: rule.id, value, keyword: keyword.trim() || null, scope },
      { onSuccess: onClose },
    );
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) {
          onClose();
        }
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t('rules.editTitle', { name: rule.counterparty_name })}</DialogTitle>
          <DialogDescription>{t('rules.editDescription')}</DialogDescription>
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
        <div className="flex flex-col gap-2">
          <Label htmlFor="rule-keyword">{t('rules.keywordLabel')}</Label>
          <Input
            id="rule-keyword"
            value={keyword}
            maxLength={100}
            onChange={(e) => {
              setKeyword(e.target.value);
            }}
          />
        </div>
        <DialogFooter className="flex-col gap-2 sm:flex-col">
          <Button
            disabled={update.isPending}
            onClick={() => {
              save('future');
            }}
          >
            {t('fixvar.change.future')}
          </Button>
          <Button
            disabled={update.isPending}
            onClick={() => {
              save('all');
            }}
          >
            {t('fixvar.change.all')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
