# Preview Before Commit — beta

- Create and refine render a 480p-class draft using the canonical timeline, with a moving watermark encoded into the video. The server uses a distinct preview preset and issues a playback URL, never a draft download URL.
- An explicit approval passes the completed draft ID. The backend requires the same user, project, sequence and timeline version, so a changed edit requires a new preview. Re-rendering uses the saved timeline without calling the AI provider.
- Native playback attempts Expo screen capture protection before displaying the draft, releases it when leaving the focused player, and does not offer external playback, sharing or download. On unsupported native devices the protected player fails closed. Browser controls discourage downloads, but browser OS recording and screenshots cannot be prevented. No DRM or protection against external cameras is claimed.
- Existing free beta resource limits remain; no new customer-facing per-revision limits were introduced. The existing per-user AI budget/rate protection still applies.
- Development/staging approved full-quality exports are **free test exports**. Production clean exports are disabled until verified purchase entitlements, atomic credit accounting and successful-delivery settlement exist. No payment provider is activated.
- S3 preview playback URLs expire after 10 minutes. The local-development storage stub is not a secure public media service. A playback URL is not DRM. Production deployment must use private object storage.
- Existing analysis caching remains in use. Creating another timeline version requires a new preview; identical version/preset renders are reused. Approving a preview does not rerun media analysis or the AI planner.
- SDK 55 package uses expo-screen-capture ~55.0.18. The local SDK 58 branch must install its matching dependency with `npx.cmd expo install expo-screen-capture --yarn` after merging safely. Test screenshots and recordings on physical Android and iOS devices before release.
- Local Quick Cut and AI modes both use protected preview first. Native save-to-Photos and commercial billing are separate outstanding work.
