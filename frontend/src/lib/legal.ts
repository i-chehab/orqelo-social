/**
 * Privacy policy and terms, EN/AR. A starting text written for what this
 * product does, not legal advice: have a lawyer review it before launch.
 * {app}, {company}, {email}, {country} come from the server's settings.
 */
export interface LegalSection { h: string; p: string[] }
export interface LegalDoc { title: string; updated: string; sections: LegalSection[] }

const UPDATED = "2026-12-05";

export const PRIVACY: Record<"en" | "ar", LegalDoc> = {
  en: {
    title: "Privacy policy",
    updated: UPDATED,
    sections: [
      { h: "Who we are", p: ["{app} is run by {company}. Contact us about privacy at {email}."] },
      { h: "What we collect", p: [
        "Your account: name, email address and/or mobile number, password (stored only as a one-way hash), language, and the workspaces you belong to.",
        "What you put in {app}: posts, captions, media files, notes, templates, settings and your team's activity in the workspace.",
        "Connected social accounts: when you connect Instagram, Facebook, TikTok, YouTube, LinkedIn or X, we receive the account's name, ID and access tokens from that platform. Tokens are encrypted. We also receive the numbers the platforms report about your posts (views, likes, comments, shares) and, if you turn on the comments inbox, comments on your posts.",
        "Technical data: IP address and browser type in our logs, kept for security and troubleshooting.",
      ] },
      { h: "How we use it", p: [
        "To run the service: publish the posts you schedule to the accounts you choose, show your calendar, analytics and reports, send the emails and codes you ask for, and keep your account secure.",
        "We don't sell your data and we don't use your content or your social accounts' data for advertising.",
        "If you use AI captions, the text you give is sent to our AI provider only to write the suggestions.",
      ] },
      { h: "Google and YouTube data", p: [
        "When you connect YouTube, we use YouTube API Services to upload your videos and read their statistics. By connecting, you agree to the YouTube Terms of Service (https://www.youtube.com/t/terms). Google's Privacy Policy applies to Google's handling of your data: https://policies.google.com/privacy.",
        "Our use of information received from Google APIs follows the Google API Services User Data Policy, including its Limited Use requirements.",
        "You can remove our access at any time from your Google account's security settings: https://myaccount.google.com/permissions.",
      ] },
      { h: "Where data is stored", p: [
        "Data is stored with our hosting and storage providers. Media you upload is stored in object storage and served from a public web address so the platforms can fetch it when your post goes out.",
      ] },
      { h: "Sharing", p: [
        "We share data only with: the social platforms you publish to (what you post), service providers that help us run {app} (hosting, storage, email and SMS delivery, AI captions), and authorities when the law requires it.",
      ] },
      { h: "How long we keep it", p: [
        "We keep your data while your account or workspace exists. When you disconnect a social account we delete its tokens and revoke our access where the platform allows. When a workspace is deleted, its posts, media and connected accounts are deleted. Logs are kept for a limited time.",
      ] },
      { h: "Your choices and rights", p: [
        "You can export a workspace's data (Settings > Export the workspace), change your details on your account page, turn off emails, disconnect accounts, and ask us to delete your account by writing to {email}.",
        "To ask Meta (Facebook/Instagram) to have us delete data from your Facebook login, use Facebook's settings: Settings > Apps and websites > {app} > Remove. We then delete the connected accounts' data.",
      ] },
      { h: "Children", p: ["{app} is for businesses and isn't meant for anyone under 18."] },
      { h: "Changes", p: ["We'll tell you about important changes by email or in the app."] },
    ],
  },
  ar: {
    title: "سياسة الخصوصية",
    updated: UPDATED,
    sections: [
      { h: "من نحن", p: ["تُدير {company} خدمة {app}. للتواصل بخصوص الخصوصية: {email}."] },
      { h: "ما نجمعه", p: [
        "حسابك: الاسم، والبريد الإلكتروني و/أو رقم الهاتف، وكلمة المرور (تُحفظ مشفّرة باتجاه واحد فقط)، واللغة، ومساحات العمل التي تنتمي إليها.",
        "ما تضعه في {app}: المنشورات والنصوص وملفات الوسائط والملاحظات والقوالب والإعدادات ونشاط فريقك في مساحة العمل.",
        "الحسابات المربوطة: عند ربط Instagram أو Facebook أو TikTok أو YouTube أو LinkedIn أو X نستلم من المنصة اسم الحساب ومعرّفه ورموز الوصول، والرموز تُحفظ مشفّرة. ونستلم الأرقام التي تُعلنها المنصات عن منشوراتك (المشاهدات والإعجابات والتعليقات والمشاركات)، والتعليقات على منشوراتك إن فعّلت صندوق التعليقات.",
        "بيانات تقنية: عنوان IP ونوع المتصفح في سجلاتنا، لأغراض الأمان وحل المشكلات.",
      ] },
      { h: "كيف نستخدمها", p: [
        "لتشغيل الخدمة: نشر ما تجدوله على الحسابات التي تختارها، وعرض التقويم والإحصاءات والتقارير، وإرسال الرسائل والرموز التي تطلبها، وحماية حسابك.",
        "لا نبيع بياناتك ولا نستخدم محتواك أو بيانات حساباتك على المنصات لأغراض إعلانية.",
        "عند استخدام نصوص الذكاء الاصطناعي، يُرسل النص الذي تكتبه إلى مزوّد الذكاء الاصطناعي فقط لكتابة الاقتراحات.",
      ] },
      { h: "بيانات Google وYouTube", p: [
        "عند ربط YouTube نستخدم خدمات YouTube API لرفع فيديوهاتك وقراءة إحصاءاتها. بالربط، توافق على شروط خدمة YouTube (https://www.youtube.com/t/terms). وتنطبق سياسة خصوصية Google على تعامل Google مع بياناتك: https://policies.google.com/privacy.",
        "استخدامنا للمعلومات الواردة من واجهات Google يلتزم بسياسة بيانات المستخدم لخدمات Google API، بما فيها شروط الاستخدام المحدود.",
        "يمكنك إزالة وصولنا في أي وقت من إعدادات أمان حساب Google: https://myaccount.google.com/permissions.",
      ] },
      { h: "أين تُخزَّن البيانات", p: [
        "تُخزَّن البيانات لدى مزوّدي الاستضافة والتخزين لدينا. الوسائط التي ترفعها تُخزَّن في تخزين سحابي وتُتاح عبر عنوان ويب عام لتتمكن المنصات من جلبها عند النشر.",
      ] },
      { h: "المشاركة", p: [
        "نشارك البيانات فقط مع: المنصات التي تنشر عليها (ما تنشره)، ومزوّدي الخدمات الذين يساعدوننا في تشغيل {app} (الاستضافة والتخزين وإرسال البريد والرسائل القصيرة ونصوص الذكاء الاصطناعي)، والجهات الرسمية عندما يفرض القانون ذلك.",
      ] },
      { h: "مدة الاحتفاظ", p: [
        "نحتفظ ببياناتك ما دام حسابك أو مساحة عملك موجوداً. عند فصل حساب على منصة نحذف رموزه ونلغي وصولنا حيث تسمح المنصة. وعند حذف مساحة عمل تُحذف منشوراتها ووسائطها وحساباتها المربوطة. تُحفظ السجلات لمدة محدودة.",
      ] },
      { h: "خياراتك وحقوقك", p: [
        "يمكنك تصدير بيانات مساحة العمل (الإعدادات > تصدير مساحة العمل)، وتعديل بياناتك من صفحة حسابك، وإيقاف الرسائل، وفصل الحسابات، وطلب حذف حسابك بمراسلتنا على {email}.",
        "لطلب حذف البيانات المرتبطة بتسجيل دخولك عبر Facebook، استخدم إعدادات Facebook: الإعدادات > التطبيقات والمواقع > {app} > إزالة. عندها نحذف بيانات الحسابات المربوطة.",
      ] },
      { h: "القاصرون", p: ["{app} مخصّص للأعمال وليس لمن هم دون 18 عاماً."] },
      { h: "التغييرات", p: ["سنعلمك بالتغييرات المهمة عبر البريد أو داخل التطبيق."] },
    ],
  },
};

export const TERMS: Record<"en" | "ar", LegalDoc> = {
  en: {
    title: "Terms of service",
    updated: UPDATED,
    sections: [
      { h: "The service", p: ["{app}, run by {company}, lets you plan and publish posts to social media accounts you connect. By creating an account you agree to these terms."] },
      { h: "Your account", p: [
        "Keep your sign-in details safe; you're responsible for what happens in your account. The owner of a workspace is responsible for the people they invite and their roles.",
      ] },
      { h: "Your content", p: [
        "You keep all rights to your content. You give us permission to store it and send it to the platforms you choose, only to provide the service.",
        "You're responsible for what you publish and for following each platform's rules (Meta, TikTok, YouTube, LinkedIn, X). Don't use {app} for spam, deception, or anything illegal.",
      ] },
      { h: "The platforms", p: [
        "Publishing depends on the platforms. They can change or limit their services, refuse a post, or end our access; we can't guarantee that every post goes out. We tell you in the app when a post fails.",
      ] },
      { h: "Plans and payment", p: [
        "New workspaces get a free trial. After it, a paid plan is needed to keep posting; plans, prices and limits are shown in the app. Payment is arranged with us directly for now. If a plan isn't renewed the workspace becomes read-only; your data is kept.",
      ] },
      { h: "Ending", p: [
        "You can stop at any time and export your data. We may suspend accounts that break these terms or the platforms' rules.",
      ] },
      { h: "Liability", p: [
        "The service is provided as is. To the extent the law allows, we aren't liable for indirect losses or for the platforms' actions, and our total liability is limited to what you paid us in the last 3 months.",
      ] },
      { h: "Law", p: ["These terms are governed by the laws of {country}."] },
      { h: "Contact", p: ["Questions: {email}."] },
    ],
  },
  ar: {
    title: "شروط الخدمة",
    updated: UPDATED,
    sections: [
      { h: "الخدمة", p: ["تتيح لك {app}، التي تديرها {company}، تخطيط المنشورات ونشرها على حسابات التواصل الاجتماعي التي تربطها. بإنشاء حساب فإنك توافق على هذه الشروط."] },
      { h: "حسابك", p: ["حافظ على بيانات دخولك؛ أنت مسؤول عمّا يحدث في حسابك. مالك مساحة العمل مسؤول عن الأشخاص الذين يدعوهم وأدوارهم."] },
      { h: "محتواك", p: [
        "تحتفظ بكل حقوق محتواك. وتمنحنا الإذن بتخزينه وإرساله إلى المنصات التي تختارها، فقط لتقديم الخدمة.",
        "أنت مسؤول عمّا تنشره وعن الالتزام بقواعد كل منصة (Meta وTikTok وYouTube وLinkedIn وX). لا تستخدم {app} للرسائل المزعجة أو الخداع أو أي أمر مخالف للقانون.",
      ] },
      { h: "المنصات", p: ["يعتمد النشر على المنصات. قد تغيّر خدماتها أو تقيّدها أو ترفض منشوراً أو توقف وصولنا؛ لا يمكننا ضمان نشر كل منشور. نُعلمك داخل التطبيق عند فشل أي منشور."] },
      { h: "الخطط والدفع", p: ["تحصل مساحات العمل الجديدة على تجربة مجانية. بعدها تلزم خطة مدفوعة لمتابعة النشر؛ الخطط والأسعار والحدود معروضة في التطبيق. يُرتَّب الدفع معنا مباشرة حالياً. إن لم تُجدَّد الخطة تصبح مساحة العمل للقراءة فقط، وتبقى بياناتك محفوظة."] },
      { h: "الإنهاء", p: ["يمكنك التوقف في أي وقت وتصدير بياناتك. وقد نعلّق الحسابات التي تخالف هذه الشروط أو قواعد المنصات."] },
      { h: "المسؤولية", p: ["تُقدَّم الخدمة كما هي. وبالقدر الذي يسمح به القانون، لسنا مسؤولين عن الخسائر غير المباشرة ولا عن تصرفات المنصات، وتقتصر مسؤوليتنا الإجمالية على ما دفعته لنا خلال الأشهر الثلاثة الأخيرة."] },
      { h: "القانون", p: ["تخضع هذه الشروط لقوانين {country}."] },
      { h: "التواصل", p: ["للأسئلة: {email}."] },
    ],
  },
};

export function fill(text: string, vars: Record<string, string>): string {
  return text.replace(/\{(\w+)\}/g, (m, k) => vars[k] || m);
}
