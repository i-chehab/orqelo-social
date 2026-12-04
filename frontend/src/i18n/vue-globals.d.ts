import type { t, tn } from "./index";

declare module "vue" {
  interface ComponentCustomProperties {
    $t: typeof t;
    $tn: typeof tn;
  }
}

export {};
