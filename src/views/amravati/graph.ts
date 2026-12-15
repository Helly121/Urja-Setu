import graphRaw from '../../data/amravatiGraph.json';

export interface GraphEdge {
  a: number;
  b: number;
  km: number;
  estimated: boolean;
}

export interface AdjacencyNeighbor {
  to: number;
  km: number;
  estimated: boolean;
}

export interface PathHop {
  from: number;
  to: number;
  km: number;
  estimated: boolean;
}

export interface ShortestPathResult {
  path: number[];
  totalKm: number;
  hops: PathHop[];
}

const parsedGraph = graphRaw as { edges: GraphEdge[] };

export const AMRAVATI_EDGES: GraphEdge[] = parsedGraph.edges;

export function buildAdjacencyList(edges: GraphEdge[] = AMRAVATI_EDGES): Map<number, AdjacencyNeighbor[]> {
  const adj = new Map<number, AdjacencyNeighbor[]>();
  const ensure = (n: number) => {
    if (!adj.has(n)) adj.set(n, []);
  };
  for (const edge of edges) {
    ensure(edge.a);
    ensure(edge.b);
    adj.get(edge.a)!.push({ to: edge.b, km: edge.km, estimated: edge.estimated });
    adj.get(edge.b)!.push({ to: edge.a, km: edge.km, estimated: edge.estimated });
  }
  for (const list of adj.values()) {
    list.sort((x, y) => x.to - y.to);
  }
  return adj;
}

export const AMRAVATI_ADJACENCY: Map<number, AdjacencyNeighbor[]> = buildAdjacencyList(AMRAVATI_EDGES);

/**
 * Dijkstra shortest path by road distance (km) over the offline Amravati graph.
 */
export function shortestPathByKm(
  fromNo: number,
  toNo: number,
  adj: Map<number, AdjacencyNeighbor[]> = AMRAVATI_ADJACENCY,
): ShortestPathResult {
  if (!adj.has(fromNo) || !adj.has(toNo)) {
    return { path: [], totalKm: Number.POSITIVE_INFINITY, hops: [] };
  }
  if (fromNo === toNo) {
    return { path: [fromNo], totalKm: 0, hops: [] };
  }

  const dist = new Map<number, number>();
  const prev = new Map<number, { from: number; edge: AdjacencyNeighbor }>();
  const visited = new Set<number>();

  for (const node of adj.keys()) {
    dist.set(node, Number.POSITIVE_INFINITY);
  }
  dist.set(fromNo, 0);

  while (visited.size < adj.size) {
    let current: number | null = null;
    let bestD = Number.POSITIVE_INFINITY;
    for (const [node, d] of dist.entries()) {
      if (visited.has(node)) continue;
      if (d < bestD || (d === bestD && current !== null && node < current)) {
        bestD = d;
        current = node;
      }
    }
    if (current === null || !Number.isFinite(bestD)) break;
    if (current === toNo) break;
    visited.add(current);

    const neighbors = adj.get(current) ?? [];
    for (const edge of neighbors) {
      if (visited.has(edge.to)) continue;
      const alt = bestD + edge.km;
      const curBest = dist.get(edge.to) ?? Number.POSITIVE_INFINITY;
      if (alt < curBest) {
        dist.set(edge.to, alt);
        prev.set(edge.to, { from: current, edge });
      }
    }
  }

  const finalDist = dist.get(toNo) ?? Number.POSITIVE_INFINITY;
  if (!Number.isFinite(finalDist)) {
    return { path: [], totalKm: Number.POSITIVE_INFINITY, hops: [] };
  }

  const path: number[] = [];
  const hops: PathHop[] = [];
  let cursor: number | undefined = toNo;
  while (cursor !== undefined) {
    path.unshift(cursor);
    if (cursor === fromNo) break;
    const step = prev.get(cursor);
    if (!step) break;
    hops.unshift({
      from: step.from,
      to: cursor,
      km: step.edge.km,
      estimated: step.edge.estimated,
    });
    cursor = step.from;
  }

  return {
    path,
    totalKm: Number(finalDist.toFixed(1)),
    hops,
  };
}

/**
 * Helper returning the shortest sequence of centre numbers from hubNo to nodeNo.
 */
export function pathTo(hubNo: number, nodeNo: number): number[] {
  return shortestPathByKm(hubNo, nodeNo).path;
}
