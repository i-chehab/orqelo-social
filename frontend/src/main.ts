import { createApp } from "vue";
import App from "./App.vue";
import { t, tn } from "./i18n";
import { router } from "./router";
import "./styles.css";

const app = createApp(App);
app.config.globalProperties.$t = t;
app.config.globalProperties.$tn = tn;
app.use(router).mount("#app");
