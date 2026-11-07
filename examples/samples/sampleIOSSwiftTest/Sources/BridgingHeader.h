// The iOS slice ships the C ABI as a static library; the Swift wrapper's
// `#if os(iOS)` path references these symbols directly instead of `dlopen`.
#import <kylinkeystore.h>
