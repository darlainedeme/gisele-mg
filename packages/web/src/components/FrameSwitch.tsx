
import { setFrame, useFrame } from "../frame";

/** The frame switch, at the head of Settings: v4 by default, v3 one untick away. */
export function FrameSwitch() {
  const f = useFrame();
  return (
    <label className="frame-switch" data-testid="frame-switch">
      <input type="checkbox" checked={f === "v4"} onChange={(e) => setFrame(e.target.checked ? "v4" : "v3")} />{" "}
      <span>
        Map as the canvas
        <span className="note">
          {" "}
          The map fills the window and the page floats over it in a panel you can widen. Off: the earlier frame, the
          map and the page side by side.
        </span>
      </span>
    </label>
  );
}
