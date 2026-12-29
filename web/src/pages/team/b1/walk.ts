const walkMs = 1600;

export function animateWalk(container: HTMLElement, finish: () => void) {
  const gate = container.querySelector<HTMLImageElement>(".gate-art");
  const room = container.querySelector<HTMLImageElement>(".room-art");
  const start = document.timeline.currentTime;
  if (!gate?.animate || !room?.animate || start === null) {
    finish();
    return;
  }

  const style = getComputedStyle(container);
  const number = (name: string) => Number(style.getPropertyValue(name));
  const exitScale = number("--gate-exit-scale");
  const coverProgress = number("--armoury-cover-progress");
  const initialScale = number("--armoury-start-scale");
  const brightness = number("--armoury-start-brightness");
  const saturation = number("--armoury-start-saturation");
  const warmth = number("--armoury-start-warmth");
  const foreground: Keyframe[] = [];
  const background: Keyframe[] = [];

  // Sample the depth curves once so the browser can interpolate the two artwork layers
  // without updating an inherited property on each frame.
  const samples = 160;
  for (let i = 0; i <= samples; i++) {
    const progress = i / samples;
    const distance = Math.max(0, 1 - progress / coverProgress);
    const light = 1 - progress;
    const gateScale = 1 / (1 - (1 - 1 / exitScale) * progress);
    const roomScale = initialScale / (initialScale + (1 - initialScale) * distance ** 2);
    foreground.push({ transform: `scale(${gateScale})` });
    background.push({
      transform: `scale(${roomScale})`,
      filter: `brightness(${1 + (brightness - 1) * light}) saturate(${1 + (saturation - 1) * light}) sepia(${warmth * light})`,
    });
  }

  const timing: KeyframeAnimationOptions = {
    duration: walkMs,
    easing: "cubic-bezier(0.42, 0, 0.35, 1)",
    fill: "both",
  };
  const gateMotion = gate.animate(foreground, timing);
  const roomMotion = room.animate(background, timing);
  gateMotion.startTime = roomMotion.startTime = start;
  gateMotion.onfinish = finish;
  const timeout = setTimeout(finish, walkMs + 1100);
  return () => {
    clearTimeout(timeout);
    gateMotion.onfinish = null;
    gateMotion.cancel();
    roomMotion.cancel();
  };
}
