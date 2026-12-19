// The few d3-hierarchy functions the preview uses (the package ships no types).
declare module "d3-hierarchy" {
  export interface Node<T> {
    data: T
    value?: number
    x0: number; y0: number; x1: number; y1: number
    x: number; y: number; r: number
    leaves(): Node<T>[]
    sum(value: (d: T) => number): Node<T>
  }
  export function hierarchy<T>(data: T, children?: (d: T) => T[] | undefined): Node<T>
  export function treemap<T>(): { size(s: [number, number]): ReturnType<typeof treemap<T>>; paddingInner(p: number): ReturnType<typeof treemap<T>>; round(r: boolean): ReturnType<typeof treemap<T>>; (root: Node<T>): Node<T> }
  export function pack<T>(): { size(s: [number, number]): ReturnType<typeof pack<T>>; padding(p: number): ReturnType<typeof pack<T>>; (root: Node<T>): Node<T> }
}
