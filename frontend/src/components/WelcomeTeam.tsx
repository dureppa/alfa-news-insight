import egor from "../assets/team/egor-dubovik.png";
import anna from "../assets/team/anna-spirina.png";
import nikita from "../assets/team/nikita-boldyrev.png";
import olga from "../assets/team/olga-lukyanenko.png";
import vsevolod from "../assets/team/vsevolod-kovalev.png";
import { copy } from "../copy";

const portraits: Record<(typeof copy.welcomeTeamMembers)[number]["id"], string> = {
  egor,
  anna,
  nikita,
  olga,
  vsevolod,
};

export function WelcomeTeam() {
  return (
    <section className="welcome-team" id="team" aria-labelledby="welcome-team-title" tabIndex={-1}>
      <div className="welcome-team-head">
        <div>
          <p className="welcome-eyebrow">{copy.welcomeTeamEyebrow}</p>
          <h2 id="welcome-team-title">{copy.welcomeTeamTitle}</h2>
          <p className="welcome-team-lede">{copy.welcomeTeamLede}</p>
        </div>
      </div>
      <ul className="welcome-team-grid">
        {copy.welcomeTeamMembers.map((member) => (
          <li className="welcome-team-card" key={member.id}>
            <div className="welcome-team-photo">
              <img
                src={portraits[member.id]}
                alt={member.name}
                width={290}
                height={377}
                loading="lazy"
                decoding="async"
              />
            </div>
            <div className="welcome-team-caption">
              <h3>{member.name}</h3>
              <p className="welcome-team-role">{member.role}</p>
              <div className="welcome-team-education">
                <p>{member.university}</p>
                <p>{copy.welcomeTeamCourse}</p>
                <p>{member.education}</p>
              </div>
              <a className="welcome-team-email" href={`mailto:${member.email}`}>
                {member.email.slice(0, member.email.indexOf("@"))}
                <wbr />
                {member.email.slice(member.email.indexOf("@"))}
              </a>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
