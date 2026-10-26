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
