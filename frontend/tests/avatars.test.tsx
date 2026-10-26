import { readFileSync } from "node:fs";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { fetchProfile } from "../src/api";
import { profileAvatar, profileAvatars } from "../src/avatars";
import { copy } from "../src/copy";

function mockProfile(avatarId: unknown) {
  const profile = {
    id: "avatar-test",
    name: "Оля",
    companyId: null,
    companyName: null,
    directionId: "finance",
    directionName: "Финансы",
    history: [],
    favorites: [],
    avatarId,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const body =
        url === "/api/profile"
          ? profile
          : url === "/api/insights/marks"
            ? { favorites: [], usefulness: [] }
            : { cards: [], nextCursor: null };
      return new Response(JSON.stringify(body), {
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
}

afterEach(() => vi.unstubAllGlobals());

it("has ten distinct local avatars and uses the saved server selection", async () => {
  expect(profileAvatars).toHaveLength(10);
  expect(new Set(profileAvatars).size).toBe(10);
  mockProfile(8);
  const page = render(
    <MemoryRouter initialEntries={["/home"]}>
      <App />
    </MemoryRouter>,
  );
  const avatar = await screen.findByRole("button", { name: copy.profileMenu });
  expect(within(avatar).getByRole("presentation")).toHaveAttribute("src", profileAvatars[8]);
  page.unmount();
  render(
    <MemoryRouter initialEntries={["/home"]}>
      <App />
    </MemoryRouter>,
  );
  const restored = await screen.findByRole("button", { name: copy.profileMenu });
  expect(within(restored).getByRole("presentation")).toHaveAttribute("src", profileAvatars[8]);
});

it.each([undefined, null, -1, 10, 2.5, "3", NaN])(
  "uses avatar zero for an invalid or legacy ID %s",
  async (avatarId) => {
    mockProfile(avatarId);
    expect((await fetchProfile())?.avatarId).toBe(0);
    expect(profileAvatar(avatarId as number | undefined)).toBe(profileAvatars[0]);
  },
);

it("centers the visible avatar in a snug black circle without the browser button border", async () => {
  const file = decodeURIComponent(import.meta.url.slice("file://".length));
  const frontendDir = file.slice(0, file.lastIndexOf("/tests/"));
  const stylesheet = document.createElement("style");
  stylesheet.textContent = readFileSync(`${frontendDir}/src/styles.css`, "utf8");
  document.head.append(stylesheet);
  mockProfile(2);
  const page = render(
    <MemoryRouter initialEntries={["/home"]}>
      <App />
    </MemoryRouter>,
  );
  try {
    const avatar = await screen.findByRole("button", { name: copy.profileMenu });
    const buttonStyle = getComputedStyle(avatar);
    const imageStyle = getComputedStyle(within(avatar).getByRole("presentation"));
    expect(buttonStyle.width).toBe("40px");
    expect(buttonStyle.cursor).toBe("pointer");
    expect(buttonStyle.width).toBe(buttonStyle.height);
    expect(buttonStyle.borderTopWidth).toBe("0px");
    expect(buttonStyle.display).toBe("grid");
    expect(buttonStyle.placeItems).toBe("center");
    expect(buttonStyle.backgroundColor).toBe("rgb(13, 7, 16)");
    const scale = Number(imageStyle.transform.match(/scale\(([^)]+)\)/)?.[1]);
    const disk = Number.parseFloat(buttonStyle.width) * (220 / 256) * scale;
    expect(Math.abs(disk - Number.parseFloat(buttonStyle.width))).toBeLessThan(1);
  } finally {
    page.unmount();
    stylesheet.remove();
  }
});
