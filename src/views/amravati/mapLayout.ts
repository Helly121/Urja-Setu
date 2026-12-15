import type { AmravatiCentre } from '../../data/amravatiSites';

export interface ScreenPoint {
  x: number;
  y: number;
}

export interface ScreenRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface CentreCluster {
  id: string;
  members: AmravatiCentre[];
  containsHub: boolean;
  lat: number;
  lng: number;
  screen: ScreenPoint;
}

export function rectsOverlap(a: ScreenRect, b: ScreenRect): boolean {
  return !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom);
}

/**
 * Greedy pixel-space clustering (V2.2).
 * Exempt nodes (selected or active in current cycle) never get absorbed into a cluster.
 */
export function clusterCentresInScreenSpace(
  centres: AmravatiCentre[],
  screenByNo: Map<number, ScreenPoint>,
  exemptNos: Set<number>,
  clusterRadiusPx: number,
  enabled: boolean,
): { singles: AmravatiCentre[]; clusters: CentreCluster[] } {
  if (!enabled) {
    return { singles: [...centres], clusters: [] };
  }

  const singles: AmravatiCentre[] = [];
  const candidates: Array<{ centre: AmravatiCentre; pt: ScreenPoint }> = [];

  for (const c of centres) {
    const pt = screenByNo.get(c.no);
    if (!pt || exemptNos.has(c.no)) {
      singles.push(c);
    } else {
      candidates.push({ centre: c, pt });
    }
  }

  const groups: Array<{ seedPt: ScreenPoint; members: Array<{ centre: AmravatiCentre; pt: ScreenPoint }> }> = [];
  const r2 = clusterRadiusPx * clusterRadiusPx;

  for (const item of candidates) {
    let matchedGroup = null;
    for (const g of groups) {
      const dx = item.pt.x - g.seedPt.x;
      const dy = item.pt.y - g.seedPt.y;
      if (dx * dx + dy * dy <= r2) {
        matchedGroup = g;
        break;
      }
    }
    if (matchedGroup) {
      matchedGroup.members.push(item);
    } else {
      groups.push({ seedPt: item.pt, members: [item] });
    }
  }

  const clusters: CentreCluster[] = [];
  for (const g of groups) {
    if (g.members.length < 2) {
      singles.push(g.members[0].centre);
      continue;
    }
    const members = g.members.map((m) => m.centre).sort((a, b) => a.no - b.no);
    const n = members.length;
    const lat = members.reduce((s, m) => s + m.lat, 0) / n;
    const lng = members.reduce((s, m) => s + m.lng, 0) / n;
    const sx = g.members.reduce((s, m) => s + m.pt.x, 0) / n;
    const sy = g.members.reduce((s, m) => s + m.pt.y, 0) / n;
    clusters.push({
      id: `cluster-${members.map((m) => m.no).join('-')}`,
      members,
      containsHub: members.some((m) => m.kind === 'hub' || m.no === 0),
      lat,
      lng,
      screen: { x: sx, y: sy },
    });
  }

  return { singles, clusters };
}

export interface LabelCandidate {
  key: string;
  priority: number; // smaller = higher priority
  anchor: ScreenPoint;
  text: string;
  markerRadiusPx: number;
}

/**
 * Greedy screen-space label collision pass (V2.3 & V2.4).
 * Returns the Set of candidate keys accepted without overlapping earlier placed rects.
 */
export function selectNonOverlappingLabels(
  candidates: LabelCandidate[],
  maxWidthPx: number,
  fontPx: number,
  initialBlockedRects: ScreenRect[] = [],
): Set<string> {
  const sorted = [...candidates].sort((a, b) => a.priority - b.priority);
  const placed: ScreenRect[] = [...initialBlockedRects];
  const accepted = new Set<string>();
  const charW = fontPx * 0.6;
  const pillH = 20;

  for (const cand of sorted) {
    const estWidth = Math.min(maxWidthPx, Math.max(26, Math.round(cand.text.length * charW + 14)));
    const top = cand.anchor.y + cand.markerRadiusPx + 4;
    const rect: ScreenRect = {
      left: cand.anchor.x - estWidth / 2 - 2,
      top: top - 2,
      right: cand.anchor.x + estWidth / 2 + 2,
      bottom: top + pillH + 2,
    };

    let hits = false;
    for (const r of placed) {
      if (rectsOverlap(rect, r)) {
        hits = true;
        break;
      }
    }
    if (!hits) {
      placed.push(rect);
      accepted.add(cand.key);
    }
  }

  return accepted;
}
