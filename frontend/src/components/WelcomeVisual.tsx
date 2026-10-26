import { ChartColumnThreeAscMIcon } from "@alfalab/icons-glyph/ChartColumnThreeAscMIcon";
import { MagicWandMIcon } from "@alfalab/icons-glyph/MagicWandMIcon";
import { NavigationNewsMIcon } from "@alfalab/icons-glyph/NavigationNewsMIcon";
import { UserMIcon } from "@alfalab/icons-glyph/UserMIcon";
import { useId } from "react";
import orb from "../assets/welcome-glass-orb.png";
import { copy } from "../copy";

const featureIcons = [NavigationNewsMIcon, MagicWandMIcon, ChartColumnThreeAscMIcon];
const orbitPlanes = ["primary", "secondary"] as const;

export function WelcomeBackdrop() {
  return (
    <div className="welcome-backdrop" aria-hidden="true">
      {["top", "left", "right", "bottom"].map((position) => (
        <img
          key={position}
          className={`welcome-edge-orb welcome-edge-${position}`}
          src={orb}
          alt=""
          width={1024}
          height={1024}
        />
      ))}
      <div className="welcome-starfield" />
    </div>
  );
}

export function WelcomeTicker() {
  return (
    <div className="welcome-ticker">
      <div className="welcome-ticker-track">
        {[false, true].map((duplicate) => (
          <ul key={String(duplicate)} aria-hidden={duplicate || undefined}>
            {copy.welcomeTicker.map((word) => (
              <li key={word}>
                {word}
                <span aria-hidden="true">✦</span>
              </li>
            ))}
          </ul>
        ))}
      </div>
    </div>
  );
}

/** Art is inert: the real content, controls and fields remain HTML. */
export function WelcomeVisual({ profile = false }: { profile?: boolean }) {
  return (
    <div className={`welcome-visual${profile ? " welcome-visual-profile" : ""}`}>
      <div className="welcome-orbit-scene" aria-hidden="true">
        <div className="welcome-scene-float">
          {orbitPlanes.map((plane) => (
            <div key={plane} className={`welcome-orbit welcome-orbit-back welcome-orbit-${plane}`}>
              <Orbit />
            </div>
          ))}
          <img
            className="welcome-sphere"
            src={orb}
            alt=""
            width={1024}
            height={1024}
            fetchPriority={profile ? "auto" : "high"}
          />
          {orbitPlanes.map((plane) => (
            <div key={plane} className={`welcome-orbit welcome-orbit-front welcome-orbit-${plane}`}>
              <Orbit front />
            </div>
          ))}
          <div className="welcome-satellite-track">
            <img
              className="welcome-satellite welcome-satellite-one"
              src={orb}
              alt=""
              width={1024}
              height={1024}
            />
            <img
              className="welcome-satellite welcome-satellite-two"
              src={orb}
              alt=""
              width={1024}
              height={1024}
            />
            <img
              className="welcome-satellite welcome-satellite-three"
              src={orb}
              alt=""
              width={1024}
              height={1024}
            />
          </div>
          <div className="welcome-glass-symbol">
            <div className="welcome-glass-sheet" />
            {profile ? (
              <UserMIcon />
            ) : (
              <div className="welcome-document">
                <div className="welcome-document-head">
                  <i />
                  <i />
                </div>
                <i />
                <i />
                <i />
                <i />
              </div>
            )}
          </div>
        </div>
      </div>
      {!profile ? (
        <ul className="welcome-features">
          {copy.welcomeFeatures.map((feature, index) => {
            const Icon = featureIcons[index];
            return (
              <li className={`welcome-feature welcome-feature-${index + 1}`} key={feature.title}>
                <span className="welcome-feature-icon" aria-hidden="true">
                  <Icon />
                </span>
                <div>
                  <h2>{feature.title}</h2>
                  <p>{feature.body}</p>
                </div>
                <span className="welcome-feature-number" aria-hidden="true">
                  0{index + 1}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

function Orbit({ front = false }: { front?: boolean }) {
  const id = useId();
  const clipId = `${id}-half`;
  const depthId = `${id}-depth`;
  const fadeId = `${id}-fade`;
  return (
    <svg viewBox="0 0 600 480" fill="none">
      <defs>
        <clipPath id={clipId}>
          <rect x="-20" y={front ? 240 : -20} width="640" height="260" />
        </clipPath>
        <linearGradient id={fadeId} gradientUnits="userSpaceOnUse" x1="0" y1="132" x2="0" y2="348">
          <stop offset="0" stopColor="white" stopOpacity="0.12" />
          <stop offset="0.4" stopColor="white" stopOpacity="0.2" />
          <stop offset="0.5" stopColor="white" stopOpacity="0.35" />
          <stop offset="0.65" stopColor="white" stopOpacity="1" />
          <stop offset="1" stopColor="white" stopOpacity="1" />
        </linearGradient>
        <mask id={depthId} maskUnits="userSpaceOnUse" x="-20" y="-20" width="640" height="520">
          <rect x="-20" y="-20" width="640" height="520" fill={`url(#${fadeId})`} />
        </mask>
      </defs>
      <g clipPath={`url(#${clipId})`}>
        <ellipse cx="300" cy="240" rx="275" ry="108" className="welcome-orbit-line" />
        <ellipse
          cx="300"
          cy="240"
          rx="275"
          ry="108"
          pathLength="100"
          className="welcome-orbit-spark"
          mask={`url(#${depthId})`}
        />
      </g>
    </svg>
  );
}
