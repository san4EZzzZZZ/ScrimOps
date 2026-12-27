/** One URL routing model shared by the independently composed desktop/mobile screens. */
export const platformViews=['home','calendar','preferences','privacy','support','support-admin','plans','faq','offline','design-system','challenges','achievements','duels','team-history','not-found','riot-help','about','data-policy','terms','games','login','signup','reset','new-password','account','players','teams','my-listing','my-teams','invitations','applications','scrims','scrim-search','practice-queue','team-results','notifications','tournaments','training','game-accounts','team-training','disputes','builds'] as const;
export type PlatformView=typeof platformViews[number];
export function isPlatformView(view:string):view is PlatformView{return (platformViews as readonly string[]).includes(view)}
