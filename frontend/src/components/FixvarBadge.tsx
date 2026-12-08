import { useTranslation } from 'react-i18next';
import { Badge } from '@/components/ui/badge';
import type { Fixvar, FixvarStatus } from '@/lib/api';

type Props = { fixvar: Fixvar | null; status: FixvarStatus };

/** Fixed or variable; a suggestion is marked as such and drawn as outline. */
export function FixvarBadge({ fixvar, status }: Props) {
  const { t } = useTranslation();
  const label = fixvar ? t(`fixvar.${fixvar}`) : t('fixvar.uncategorized');
  if (status === 'confirmed' && fixvar) {
    return <Badge variant="secondary">{label}</Badge>;
  }
  return (
    <Badge variant="outline" className="text-muted-foreground">
      {status === 'suggested' ? t('fixvar.suggested', { value: label }) : label}
    </Badge>
  );
}
