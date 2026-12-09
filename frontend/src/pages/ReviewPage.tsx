import { ChevronDown, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FixvarBadge } from '@/components/FixvarBadge';
import { Button } from '@/components/ui/button';
import type { Decision, ReviewGroup } from '@/lib/api';
import { useFormat } from '@/lib/format';
import { useDecide, useReview } from '@/lib/queries';
import { amountClass } from '@/lib/utils';

type Props = { accountId: string };

const DECISIONS: Decision[] = ['accept', 'fixed', 'variable', 'none'];

/** Transactions still to be reviewed, one group per counterparty. */
export function ReviewPage({ accountId }: Props) {
  const { t } = useTranslation();
  const review = useReview(accountId);
  const decide = useDecide(accountId);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  if (!review.data) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>;
  }
  const groups = review.data.groups;
  const suggested = groups.filter((g) => g.suggestion !== null).map((g) => g.key);
  const chosen = groups.filter((g) => selected.has(g.key)).map((g) => g.key);

  const apply = (keys: string[], decision: Decision) => {
    decide.mutate(
      { keys, decision },
      {
        onSuccess: () => {
          setSelected(new Set());
        },
      },
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-lg font-semibold">
          {t('review.title', { count: review.data.count })}
        </h2>
        <Button
          disabled={suggested.length === 0 || decide.isPending}
          onClick={() => {
            apply(suggested, 'accept');
          }}
        >
          {t('review.acceptAll')}
        </Button>
      </div>

      {groups.length === 0 ? (
        <p className="text-muted-foreground">{t('review.done')}</p>
      ) : (
        <>
          <div
            role="toolbar"
            aria-label={t('review.selection')}
            className="flex flex-wrap items-center gap-2 rounded-md border p-2 text-sm"
          >
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={chosen.length === groups.length}
                onChange={(event) => {
                  setSelected(new Set(event.target.checked ? groups.map((g) => g.key) : []));
                }}
              />
              {t('review.selectAll')}
            </label>
            <span className="mr-auto text-muted-foreground">
              {t('review.selected', { count: chosen.length })}
            </span>
            {DECISIONS.map((decision) => (
              <Button
                key={decision}
                size="sm"
                variant="outline"
                disabled={chosen.length === 0 || decide.isPending}
                onClick={() => {
                  apply(chosen, decision);
                }}
              >
                {t(`review.decision.${decision}`)}
              </Button>
            ))}
          </div>
          <ul aria-label={t('review.groups')} className="flex flex-col gap-2">
            {groups.map((group) => (
              <GroupRow
                key={group.key}
                group={group}
                checked={selected.has(group.key)}
                busy={decide.isPending}
                onCheck={(checked) => {
                  const next = new Set(selected);
                  if (checked) {
                    next.add(group.key);
                  } else {
                    next.delete(group.key);
                  }
                  setSelected(next);
                }}
                onDecide={(decision) => {
                  apply([group.key], decision);
                }}
              />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

type RowProps = {
  group: ReviewGroup;
  checked: boolean;
  busy: boolean;
  onCheck: (checked: boolean) => void;
  onDecide: (decision: Decision) => void;
};

function GroupRow({ group, checked, busy, onCheck, onDecide }: RowProps) {
  const { t } = useTranslation();
  const format = useFormat();
  const [open, setOpen] = useState(false);

  return (
    <li aria-label={group.counterparty_name} className="flex flex-col gap-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-3">
        <input
          type="checkbox"
          aria-label={t('review.select', { name: group.counterparty_name })}
          checked={checked}
          onChange={(event) => {
            onCheck(event.target.checked);
          }}
        />
        <button
          type="button"
          className="flex items-center gap-1 font-medium"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
        >
          {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
          {group.counterparty_name}
        </button>
        <span className="text-sm text-muted-foreground">
          {t(`direction.${group.direction}`)} · {t('review.count', { count: group.count })}
        </span>
        <span className="mr-auto text-sm" data-testid="suggestion">
          {group.suggestion
            ? t('review.suggestion', {
                value: t(`fixvar.${group.suggestion}`),
                confidence: group.confidence ? t(`review.confidence.${group.confidence}`) : '',
              })
            : t('review.noSuggestion')}
        </span>
        {DECISIONS.map((decision) => (
          <Button
            key={decision}
            size="sm"
            variant={decision === 'accept' ? 'default' : 'outline'}
            disabled={busy || (decision === 'accept' && group.suggestion === null)}
            onClick={() => {
              onDecide(decision);
            }}
          >
            {t(`review.decision.${decision}`)}
          </Button>
        ))}
      </div>
      {open && (
        <table className="text-sm">
          <tbody>
            {group.items.map((item) => (
              <tr key={item.id}>
                <td className="py-1 pr-4">{format.date(item.booking_date)}</td>
                <td className={`py-1 pr-4 ${amountClass(item.amount)}`}>
                  {format.amount(item.amount)}
                </td>
                <td className="py-1 pr-4">
                  <FixvarBadge fixvar={item.fixvar} status={item.fixvar_status} />
                </td>
                <td className="max-w-md truncate py-1 text-muted-foreground">{item.purpose}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </li>
  );
}
