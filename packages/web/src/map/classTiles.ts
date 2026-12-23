// Some of a map's classes (Trees and crops draws the land cover map's tree
// cover and cropland, the rest left clear). An archive holds whole tiles, each pixel its class's
// colour, so the tile is read as it is and the pixels of every other colour are cleared: no value
// is read, made or changed.

import type { Protocol } from "pmtiles";

const SCHEME = "classes://";

/** The address of an archive drawn in the colours `keep` alone. */
export function classUrl(url: string, keep: string[]): string {
  return `${SCHEME}${keep.map((c) => c.replace("#", "").toLowerCase()).join("-")}/${url}`;
}

/** The colours and the archive of such an address; null for any other. */
export function readClassUrl(url: string): { keep: number[]; url: string } | null {
  const m = /^classes:\/\/([0-9a-f]{6}(?:-[0-9a-f]{6})*)\/(.+)$/.exec(url);
  return m ? { keep: m[1].split("-").map((c) => parseInt(c, 16)), url: m[2] } : null;
}

// The server's tiles are partly see-through, and a canvas gives such a pixel back a step or two
// off its own colour (tree cover's #006400 as #006300); two classes are never that close.
const STEPS = 3;

/** Clears every pixel whose colour is none of `keep`, in place. */
export function keepColours(data: Uint8ClampedArray, keep: number[]): void {
  const near = (c: number) =>
    keep.some((k) => Math.abs((k >> 16) - (c >> 16)) <= STEPS && Math.abs(((k >> 8) & 255) - ((c >> 8) & 255)) <= STEPS && Math.abs((k & 255) - (c & 255)) <= STEPS);
  const kept = new Map<number, boolean>();
  for (let i = 0; i < data.length; i += 4) {
    const c = (data[i] << 16) | (data[i + 1] << 8) | data[i + 2];
    let k = kept.get(c);
    if (k === undefined) kept.set(c, (k = near(c)));
    if (!k) data[i + 3] = 0;
  }
}

type Load = Protocol["tilev4"];

/** The map's `classes://` protocol, over the one that reads the archives. */
export function classProtocol(pmtiles: Protocol): Load {
  return (async (params: Parameters<Load>[0], abort: AbortController) => {
    const at = readClassUrl(params.url);
    if (!at) throw new Error("Invalid class tiles URL");
    const got = await pmtiles.tilev4({ ...params, url: `pmtiles://${at.url}` }, abort);
    if (params.type === "json") return { data: { ...(got.data as object), tiles: [`${params.url}/{z}/{x}/{y}`] } };
    if (!got.data) return got;
    const image = await createImageBitmap(new Blob([got.data as BlobPart]), { colorSpaceConversion: "none", premultiplyAlpha: "none" });
    const g = new OffscreenCanvas(image.width, image.height).getContext("2d", { willReadFrequently: true })!;
    g.drawImage(image, 0, 0);
    const pixels = g.getImageData(0, 0, image.width, image.height);
    keepColours(pixels.data, at.keep);
    return { ...got, data: await createImageBitmap(pixels) };
  }) as Load;
}
