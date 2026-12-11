import type { CSSProperties } from "react";
import type { Appearance } from "../api/contracts";

export const accents = {
  Amethyst: "#a58aff",
  Sapphire: "#6499f7",
  Emerald: "#4ec59b",
  Amber: "#e9ab60",
  Rose: "#e789af",
  Arctic: "#76c6e5",
  Graphite: "#9da0ab",
} as const;

export const hexColor = /^#[0-9a-f]{6}$/i;

function luminance(color: number[]) {
  const [red, green, blue] = color.map((value) => {
    const channel = value / 255;
    return channel <= 0.04045
      ? channel / 12.92
      : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return red * 0.2126 + green * 0.7152 + blue * 0.0722;
}

function readableAccent(hex: string, dark: boolean) {
  const rgb = [1, 3, 5].map((index) =>
    Number.parseInt(hex.slice(index, index + 2), 16),
  );
  const backdrop = luminance(dark ? [49, 44, 61] : [222, 220, 229]);
  const target = dark ? 255 : 0;
  for (let step = 0; step < 20; step++) {
    const value = rgb.map((channel) =>
      Math.round(channel + ((target - channel) * step) / 20),
    );
    const accent = luminance(value);
    if (
      (Math.max(accent, backdrop) + 0.05) /
        (Math.min(accent, backdrop) + 0.05) >=
      4.5
    )
      return `rgb(${value.join(", ")})`;
  }
  return dark ? "#fff" : "#000";
}

const densitySpacing = { compact: -2, comfortable: 0, spacious: 3 };
const motionRate = { static: 0, subtle: 0.72, balanced: 1, cinematic: 1.25 };

export function appearanceStyle(
  profile: Readonly<Appearance>,
): CSSProperties & Record<`--${string}`, string | number> {
  const accent = hexColor.test(profile.accent)
    ? profile.accent
    : accents.Amethyst;
  const neutral = accent === accents.Amethyst;
  const spacing = densitySpacing[profile.density];
  const motion = profile.motion !== "static";
  return {
    "--profile-accent": accent,
    "--accent-light": neutral ? "#6342b4" : readableAccent(accent, false),
    "--accent-dark": neutral ? "#c9b8ff" : readableAccent(accent, true),
    "--profile-opacity": `${profile.opacity}%`,
    "--profile-glass": `${profile.glass}%`,
    "--glass-blur": `${profile.glass === 0 ? 0 : profile.blur}px`,
    "--profile-glow": `${profile.glow / 2}%`,
    "--radius-panel": `${profile.radius}px`,
    "--radius-feature": `${profile.radius + 7}px`,
    "--radius-control": `${Math.max(7, profile.radius - 7)}px`,
    "--space-3": `${12 + spacing}px`,
    "--space-4": `${16 + spacing}px`,
    "--space-5": `${20 + spacing}px`,
    "--space-6": `${24 + spacing}px`,
    "--control-height": `${38 + spacing}px`,
    "--profile-rate": (motionRate[profile.motion] * 100) / profile.speed,
    "--profile-effects": motion ? 1 : 0,
    "--ambient-name":
      profile.ambient && ["balanced", "cinematic"].includes(profile.motion)
        ? "optical-float"
        : "none",
    "--ambient-depth": profile.motion === "cinematic" ? "7px" : "4px",
    "--spotlight-factor": motion && profile.spotlight ? 1 : 0,
    "--parallax-factor":
      motion && profile.parallax ? (profile.motion === "subtle" ? 0.45 : 1) : 0,
    "--page-motion": profile.page_transitions ? 1 : 0,
  };
}
