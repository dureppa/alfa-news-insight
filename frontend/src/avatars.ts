import robot from "./assets/avatars/robot.svg?no-inline";
import penguin from "./assets/avatars/penguin.svg?no-inline";
import bear from "./assets/avatars/bear.svg?no-inline";
import bull from "./assets/avatars/bull.svg?no-inline";
import dog from "./assets/avatars/dog.svg?no-inline";
import fox from "./assets/avatars/fox.svg?no-inline";
import astronaut from "./assets/avatars/astronaut.svg?no-inline";
import owl from "./assets/avatars/owl.svg?no-inline";
import panda from "./assets/avatars/panda.svg?no-inline";
import star from "./assets/avatars/star.svg?no-inline";

export const profileAvatars = [
  robot,
  penguin,
  bear,
  bull,
  dog,
  fox,
  astronaut,
  owl,
  panda,
  star,
] as const;

export function profileAvatar(avatarId: number | undefined): string {
  return avatarId !== undefined && Number.isInteger(avatarId) && profileAvatars[avatarId]
    ? profileAvatars[avatarId]
    : profileAvatars[0];
}
