import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { fetchProfile, saveProfile } from "./api";
import { copy } from "./copy";
import type { DemoProfile } from "./types";

type ProfileState =
  | { status: "loading" }
  | { status: "anonymous" }
  | { status: "error"; message: string }
  | { status: "ready"; profile: DemoProfile };

type ProfileValue = {
  status: ProfileState["status"];
  message: string;
  profile: DemoProfile | null;
  reloadProfile: () => void;
  replaceProfile: (profile: DemoProfile) => void;
  createProfile: (input: {
    name: string;
    directionId: string;
    companyId: string | null;
    companyName: string | null;
  }) => Promise<DemoProfile>;
};

const ProfileContext = createContext<ProfileValue | null>(null);

export function ProfileProvider({ children }: { children: ReactNode }) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<ProfileState>({ status: "loading" });

  useEffect(() => {
    let active = true;
    fetchProfile()
      .then((profile) => {
        if (!active) return;
        setState(profile ? { status: "ready", profile } : { status: "anonymous" });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setState({
          status: "error",
          message: reason instanceof Error ? reason.message : copy.profileMissing,
        });
      });
    return () => {
      active = false;
    };
  }, [attempt]);

  const replaceProfile = useCallback((profile: DemoProfile) => {
    setState({ status: "ready", profile });
  }, []);

  const createProfile = useCallback(
    async (input: {
      name: string;
      directionId: string;
      companyId: string | null;
      companyName: string | null;
    }) => {
      const profile = await saveProfile(input);
      setState({ status: "ready", profile });
      return profile;
    },
    [],
  );

  const reloadProfile = useCallback(() => {
    setState({ status: "loading" });
    setAttempt((current) => current + 1);
  }, []);

  const value = useMemo<ProfileValue>(
    () => ({
      status: state.status,
      message: state.status === "error" ? state.message : "",
      profile: state.status === "ready" ? state.profile : null,
      reloadProfile,
      replaceProfile,
      createProfile,
    }),
    [createProfile, reloadProfile, replaceProfile, state],
  );

  return <ProfileContext.Provider value={value}>{children}</ProfileContext.Provider>;
}

export function useProfile(): ProfileValue {
  const value = useContext(ProfileContext);
  if (!value) {
    throw new Error("Профиль доступен только внутри просмотра.");
  }
  return value;
}
