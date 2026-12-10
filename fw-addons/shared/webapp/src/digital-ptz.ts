// Digital pan/zoom with mouse and touch gestures. Copied from my digital-ptz.js in AlexxIT/WebRTC
// (custom_components/webrtc/www/digital-ptz.js, master at 54145d5; generated from
// https://github.com/dbuezas/pan-zoom-controller/blob/main/src/digital-ptz.ts).
// Trimmed for this page, gestures unchanged: every gesture is always on and the transform always persists (the
// option flags are gone), no CSS-transformed video (the matrix code is gone), and a <canvas> works like a <video>
// (its width/height stand for videoWidth/videoHeight).
const ONE_FINGER_ZOOM_SPEED = 1 / 200; // 1 scale every 200px
const DBL_CLICK_MS = 400;
const MAX_ZOOM = 10;
// the element that shows the picture: a <video>, or a <canvas> whose width/height are the picture size
type Picture = HTMLVideoElement | HTMLCanvasElement;
type Render = (transition?: boolean) => void;
interface GestureParam { containerEl: HTMLElement; transform: Transform; render: Render }
export class DigitalPTZ {
  readonly recomputeRects: () => void;
  readonly render: Render;
  private readonly containerEl: HTMLElement;
  private readonly transformEl: HTMLElement;
  private readonly videoEl: Picture;
  private readonly transform: Transform;
  private readonly offHandles: (() => void)[];
  private readonly resizeObserver: ResizeObserver;
  constructor(containerEl: HTMLElement, transformEl: HTMLElement, videoEl: Picture, options: { persist_key?: string }) {
    this.recomputeRects = () => {
      this.transform.updateRects(this.videoEl, this.containerEl);
      this.transform.zoomAtCoords(1, 0, 0); // clamp transform
      this.render();
    };
    this.render = (transition = false) => {
      if (transition) {
        // transition is used to animate dbl click zoom
        this.transformEl.style.transition = "transform 200ms";
        setTimeout(() => {
          this.transformEl.style.transition = "";
        }, 200);
      }
      this.transformEl.style.transform = this.transform.render();
    };
    this.containerEl = containerEl;
    this.transformEl = transformEl;
    this.videoEl = videoEl;
    this.transform = new Transform(PERSIST_KEY_PREFIX + (options.persist_key || ""));
    const gestureParam: GestureParam = {
      containerEl: this.containerEl,
      transform: this.transform,
      render: this.render,
    };
    this.offHandles = [startMouseDragPan, startMouseWheel, startDoubleClickZoom, startTouchTapDragZoom,
      startTouchDragPan, startTouchPinchZoom].map((start) => start(gestureParam));
    this.videoEl.addEventListener("loadedmetadata", this.recomputeRects);
    this.videoEl.addEventListener("loadeddata", this.recomputeRects);
    this.resizeObserver = new ResizeObserver(this.recomputeRects);
    this.resizeObserver.observe(this.containerEl);
    this.recomputeRects();
  }
  destroy() {
    for (const off of this.offHandles) off();
    this.videoEl.removeEventListener("loadedmetadata", this.recomputeRects);
    this.videoEl.removeEventListener("loadeddata", this.recomputeRects);
    this.resizeObserver.unobserve(this.containerEl);
  }
}
/* Gestures */
const preventScroll = (e: Event): void => {
  e.preventDefault();
  e.stopPropagation();
  e.stopImmediatePropagation();
};
// the first two touches (the pinch handlers run only while two fingers are down)
const two = (touches: TouchList): [Touch, Touch] | null => {
  const a = touches[0], b = touches[1];
  return a && b ? [a, b] : null;
};
const getCenter = ([a, b]: [Touch, Touch]) => ({ x: (a.pageX + b.pageX) / 2, y: (a.pageY + b.pageY) / 2 });
const getSpread = ([a, b]: [Touch, Touch]): number => Math.hypot(a.pageX - b.pageX, a.pageY - b.pageY);
function startTouchPinchZoom({ containerEl, transform, render }: GestureParam) {
  const onTouchStart = (downEvent: TouchEvent) => {
    const relevant = downEvent.touches.length === 2;
    let lastTouches = two(downEvent.touches);
    if (!relevant || !lastTouches) return;
    const onTouchMove = (moveEvent: TouchEvent) => {
      const newTouches = two(moveEvent.touches);
      if (!lastTouches || !newTouches) return;
      const oldCenter = getCenter(lastTouches);
      const newCenter = getCenter(newTouches);
      const dx = newCenter.x - oldCenter.x;
      const dy = newCenter.y - oldCenter.y;
      transform.move(dx, dy);
      const oldSpread = getSpread(lastTouches);
      const newSpread = getSpread(newTouches);
      const zoom = newSpread / oldSpread;
      transform.zoomAtCoords(zoom, newCenter.x, newCenter.y);
      lastTouches = newTouches;
      render();
      preventScroll(moveEvent);
    };
    const onTouchEnd = () =>
      containerEl.removeEventListener("touchmove", onTouchMove);
    containerEl.addEventListener("touchmove", onTouchMove);
    containerEl.addEventListener("touchend", onTouchEnd, { once: true });
  };
  containerEl.addEventListener("touchstart", onTouchStart);
  return () => containerEl.removeEventListener("touchstart", onTouchStart);
}
const getDist = (t1: TouchEvent, t2: TouchEvent): number => {
  const a = t1.touches[0], b = t2.touches[0];
  return a && b ? Math.hypot(a.pageX - b.pageX, a.pageY - b.pageY) : 0;
};
function startTouchTapDragZoom({ containerEl, transform, render }: GestureParam) {
  let lastEvent: TouchEvent | undefined;
  let fastClicks = 0;
  const onTouchStart = (downEvent: TouchEvent) => {
    const isFastClick =
      lastEvent && downEvent.timeStamp - lastEvent.timeStamp < DBL_CLICK_MS;
    if (!isFastClick) fastClicks = 0;
    fastClicks++;
    if (downEvent.touches.length > 1) fastClicks = 0;
    lastEvent = downEvent;
  };
  const onTouchMove = (moveEvent: TouchEvent) => {
    if (!lastEvent) return;
    if (fastClicks === 2) {
      const lastY = lastEvent.touches[0]?.pageY ?? 0;
      const currY = moveEvent.touches[0]?.pageY ?? lastY;
      transform.zoom(1 - (lastY - currY) * ONE_FINGER_ZOOM_SPEED);
      lastEvent = moveEvent;
      render();
      preventScroll(moveEvent);
    } else if (getDist(lastEvent, moveEvent) > 10) {
      fastClicks = 0;
    }
  };
  containerEl.addEventListener("touchmove", onTouchMove);
  containerEl.addEventListener("touchstart", onTouchStart);
  return () => {
    containerEl.removeEventListener("touchmove", onTouchMove);
    containerEl.removeEventListener("touchstart", onTouchStart);
  };
}
function startMouseWheel({ containerEl, transform, render }: GestureParam) {
  const onWheel = (e: WheelEvent) => {
    const zoom = 1 - e.deltaY / 1000;
    transform.zoomAtCoords(zoom, e.pageX, e.pageY);
    render();
    preventScroll(e);
  };
  containerEl.addEventListener("wheel", onWheel);
  return () => containerEl.removeEventListener("wheel", onWheel);
}
function startDoubleClickZoom({ containerEl, transform, render }: GestureParam) {
  let lastDown = 0;
  let clicks = 0;
  const onDown = (downEvent: MouseEvent) => {
    const isFastClick = downEvent.timeStamp - lastDown < DBL_CLICK_MS;
    lastDown = downEvent.timeStamp;
    if (!isFastClick) clicks = 0;
    clicks++;
    if (clicks !== 2) return;
    const onUp = (upEvent: MouseEvent) => {
      const isQuickRelease = upEvent.timeStamp - lastDown < DBL_CLICK_MS;
      const dist = Math.hypot(
        upEvent.pageX - downEvent.pageX,
        upEvent.pageY - downEvent.pageY
      );
      if (!isQuickRelease || dist > 20) return;
      const zoom = transform.scale == 1 ? 2 : 0.01;
      transform.zoomAtCoords(zoom, upEvent.pageX, upEvent.pageY);
      render(true);
    };
    window.addEventListener("mouseup", onUp, { once: true });
  };
  containerEl.addEventListener("mousedown", onDown);
  return () => containerEl.removeEventListener("mousedown", onDown);
}
function startGesturePan({ containerEl, transform, render }: GestureParam, type: "mouse" | "touch") {
  const [downName, moveName, upName] =
    type === "mouse"
      ? (["mousedown", "mousemove", "mouseup"] as const)
      : (["touchstart", "touchmove", "touchend"] as const);
  const isTouchEvent = (ev: Event): ev is TouchEvent => "TouchEvent" in window && ev instanceof TouchEvent;
  // where the pointer is: the mouse, or the first finger
  const point = (ev: Event): { pageX: number; pageY: number } | undefined =>
    isTouchEvent(ev) ? ev.touches[0] : ev instanceof MouseEvent ? ev : undefined;
  const onDown = (downEvt: Event) => {
    let last = point(downEvt);
    const onMove = (moveEvt: Event) => {
      if (isTouchEvent(moveEvt) && moveEvt.touches.length !== 1) return;
      const curr = point(moveEvt);
      if (!last || !curr) return;
      transform.move(curr.pageX - last.pageX, curr.pageY - last.pageY);
      last = curr;
      render();
      if (transform.scale !== 1) preventScroll(moveEvt);
    };
    containerEl.addEventListener(moveName, onMove);
    const onUp = () => containerEl.removeEventListener(moveName, onMove);
    window.addEventListener(upName, onUp, { once: true });
  };
  containerEl.addEventListener(downName, onDown);
  return () => containerEl.removeEventListener(downName, onDown);
}
function startTouchDragPan(params: GestureParam) {
  return startGesturePan(params, "touch");
}
function startMouseDragPan(params: GestureParam) {
  return startGesturePan(params, "mouse");
}
/** Transform */
const PERSIST_KEY_PREFIX = "webrtc-digital-ptc:";
const clamp = (value: number, min: number, max: number): number => Math.min(Math.max(value, min), max);
function getTransformedDimensions(video: Picture) {
  const videoWidth = video instanceof HTMLVideoElement ? video.videoWidth : video.width;
  const videoHeight = video instanceof HTMLVideoElement ? video.videoHeight : video.height;
  if (!videoHeight || !videoWidth) return undefined;
  return { videoWidth, videoHeight };
}
class Transform {
  scale = 1;
  x = 0;
  y = 0;
  private readonly persist_key: string;
  private containerRect: DOMRect | undefined;
  private videoRect: DOMRect | undefined;
  private readonly loadPersistedTransform: () => void;
  private readonly persistTransform: () => void;
  constructor(persist_key: string) {
    this.loadPersistedTransform = () => {
      const persist_key = this.persist_key;
      const saved = localStorage.getItem(persist_key);
      if (saved === null) return;
      try {
        const loaded: unknown = JSON.parse(saved);
        const { scale, x, y } = (loaded ?? {}) as { scale?: unknown; x?: unknown; y?: unknown };
        if (typeof scale != "number" || typeof x != "number" || typeof y != "number" || ![scale, x, y].every(Number.isFinite)) {
          throw new Error("Broken local storage");
        }
        this.x = x;
        this.y = y;
        this.scale = scale;
      } catch {
        localStorage.removeItem(persist_key);
      }
    };
    this.persistTransform = () => {
      const persist_key = this.persist_key;
      const { x, y, scale } = this;
      localStorage.setItem(persist_key, JSON.stringify({
        x,
        y,
        scale,
      }));
    };
    this.persist_key = persist_key;
    this.loadPersistedTransform();
  }
  updateRects(videoEl: Picture, containerEl: HTMLElement) {
    const containerRect = containerEl.getBoundingClientRect();
    if (containerRect.width === 0 || containerRect.height === 0) {
      // The container rect has no size yet.
      // This happens when coming back to a tab that was already opened.
      // The card will get size shortly and the size observer will call this function again.
      return;
    }
    this.containerRect = containerRect;
    const transformed = getTransformedDimensions(videoEl);
    if (!transformed) {
      // The video hasn't loaded yet.
      // Once it loads, the videometadata listener will call this function again.
      return;
    }
    // When in full screen, and if the aspect ratio of the screen differs from that of the video,
    // black bars will be shown either to the sides or above/below the video.
    // This needs to be accounted for when panning, the code below keeps track of that.
    const screenAspectRatio =
      this.containerRect.width / this.containerRect.height;
    const videoAspectRatio = transformed.videoWidth / transformed.videoHeight;
    if (videoAspectRatio > screenAspectRatio) {
      // Black bars on the top and bottom
      const videoHeight = this.containerRect.width / videoAspectRatio;
      const blackBarHeight = (this.containerRect.height - videoHeight) / 2;
      this.videoRect = new DOMRect(
        this.containerRect.x,
        blackBarHeight + this.containerRect.y,
        this.containerRect.width,
        videoHeight
      );
    } else {
      // Black bars on the sides
      const videoWidth = this.containerRect.height * videoAspectRatio;
      const blackBarWidth = (this.containerRect.width - videoWidth) / 2;
      this.videoRect = new DOMRect(
        blackBarWidth + this.containerRect.x,
        this.containerRect.y,
        videoWidth,
        this.containerRect.height
      );
    }
  }
  // dx,dy are deltas.
  move(dx: number, dy: number) {
    if (!this.videoRect) return;
    const bound = (this.scale - 1) / 2;
    this.x += dx / this.videoRect.width;
    this.y += dy / this.videoRect.height;
    this.x = clamp(this.x, -bound, bound);
    this.y = clamp(this.y, -bound, bound);
    this.persistTransform();
  }
  // x,y are relative to viewport (clientX, clientY)
  zoomAtCoords(zoom: number, x: number, y: number) {
    if (!this.containerRect || !this.videoRect) return;
    const oldScale = this.scale;
    this.scale *= zoom;
    this.scale = clamp(this.scale, 1, MAX_ZOOM);
    zoom = this.scale / oldScale;
    x = x - this.containerRect.x - this.containerRect.width / 2;
    y = y - this.containerRect.y - this.containerRect.height / 2;
    const dx = x - this.x * this.videoRect.width;
    const dy = y - this.y * this.videoRect.height;
    this.move(dx * (1 - zoom), dy * (1 - zoom));
  }
  zoom(zoom: number) {
    if (!this.containerRect || !this.videoRect) return;
    const x = this.containerRect.width / 2;
    const y = this.containerRect.height / 2;
    this.zoomAtCoords(zoom, x, y);
  }
  render(): string {
    if (!this.videoRect) return "";
    const { x, y, scale } = this;
    return `translate(${x * this.videoRect.width}px, ${
      y * this.videoRect.height
    }px) scale(${scale})`;
  }
}
