import { ChartColumnThreeAscMIcon } from "@alfalab/icons-glyph/ChartColumnThreeAscMIcon";
import { MagicWandMIcon } from "@alfalab/icons-glyph/MagicWandMIcon";
import { NavigationNewsMIcon } from "@alfalab/icons-glyph/NavigationNewsMIcon";
import { UserMIcon } from "@alfalab/icons-glyph/UserMIcon";
import { copy } from "../copy";

const featureIcons = [NavigationNewsMIcon, MagicWandMIcon, ChartColumnThreeAscMIcon];

/** Decorative geometry stays separate from the real form and feature descriptions. */
export function WelcomeVisual({ profile = false }: { profile?: boolean }) {
  return (
    <div className={`welcome-visual${profile ? " welcome-visual-profile" : ""}`}>
      <div className="welcome-orbit-scene" aria-hidden="true">
        <div className="welcome-orbit welcome-orbit-back" />
        <div className="welcome-sphere" />
        <div className="welcome-orbit welcome-orbit-front" />
        <div className="welcome-satellite welcome-satellite-one" />
        <div className="welcome-satellite welcome-satellite-two" />
        <div className="welcome-satellite welcome-satellite-three" />
        <div className="welcome-glass-symbol">
          {profile ? <UserMIcon /> : <NavigationNewsMIcon />}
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
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
