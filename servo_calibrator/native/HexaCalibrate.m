#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

@interface HexaDelegate : NSObject <NSApplicationDelegate, WKNavigationDelegate, NSWindowDelegate>
@property NSWindow *window;
@property WKWebView *web;
@property NSTask *backend;
@property NSURL *serverURL;
@property NSMutableData *startupBytes;
@property BOOL didLoad;
@end

@implementation HexaDelegate
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSString *root = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"HexaWorkspace"];
    NSMenu *menu = [NSMenu new];
    NSMenuItem *item = [NSMenuItem new]; NSMenu *sub = [NSMenu new];
    [sub addItemWithTitle:@"About Hexa Calibrate" action:@selector(showAbout:) keyEquivalent:@""];
    [sub addItem:[NSMenuItem separatorItem]];
    [sub addItemWithTitle:@"Quit Hexa Calibrate" action:@selector(terminate:) keyEquivalent:@"q"];
    item.submenu=sub; [menu addItem:item];
    NSMenuItem *edit = [[NSMenuItem alloc] initWithTitle:@"Edit" action:nil keyEquivalent:@""];
    NSMenu *editMenu=[[NSMenu alloc] initWithTitle:@"Edit"];
    [editMenu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [editMenu addItemWithTitle:@"Paste" action:@selector(paste:) keyEquivalent:@"v"];
    [editMenu addItemWithTitle:@"Select All" action:@selector(selectAll:) keyEquivalent:@"a"];
    edit.submenu=editMenu;[menu addItem:edit];NSApp.mainMenu=menu;
    NSImage *icon = [[NSImage alloc] initWithSize:NSMakeSize(256,256)];
    [icon lockFocus];
    [[NSColor colorWithRed:.19 green:.40 blue:.30 alpha:1] setFill];
    [[NSBezierPath bezierPathWithRoundedRect:NSMakeRect(12,12,232,232) xRadius:52 yRadius:52] fill];
    [@"H" drawAtPoint:NSMakePoint(63,55) withAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:155 weight:NSFontWeightMedium],NSForegroundColorAttributeName:[NSColor colorWithRed:.94 green:.95 blue:.88 alpha:1]}];
    [@"6" drawAtPoint:NSMakePoint(178,34) withAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:46 weight:NSFontWeightMedium],NSForegroundColorAttributeName:[NSColor colorWithRed:.73 green:.82 blue:.66 alpha:1]}];
    [icon unlockFocus];NSApp.applicationIconImage=icon;
    self.window=[[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,1180,870) styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable|NSWindowStyleMaskResizable backing:NSBackingStoreBuffered defer:NO];
    self.window.title=@"Hexa Calibrate";self.window.minSize=NSMakeSize(800,650);self.window.delegate=self;
    [self.window center];
    WKWebViewConfiguration *config=[WKWebViewConfiguration new];config.websiteDataStore=[WKWebsiteDataStore nonPersistentDataStore];
    self.web=[[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:config];
    self.web.autoresizingMask=NSViewWidthSizable|NSViewHeightSizable;self.web.navigationDelegate=self;
    self.window.contentView=self.web;[self.window makeKeyAndOrderFront:nil];[NSApp activateIgnoringOtherApps:YES];
    self.backend=[NSTask new];self.backend.executableURL=[NSURL fileURLWithPath:[root stringByAppendingPathComponent:@"firmware/.venv/bin/python"]];
    self.backend.arguments=@[[root stringByAppendingPathComponent:@"servo_calibrator/server.py"]];
    NSPipe *output=[NSPipe pipe], *error=[NSPipe pipe];self.backend.standardOutput=output;self.backend.standardError=error;
    error.fileHandleForReading.readabilityHandler=^(NSFileHandle *h){[h availableData];};
    self.startupBytes=[NSMutableData new];
    __weak HexaDelegate *weakSelf=self;
    output.fileHandleForReading.readabilityHandler=^(NSFileHandle *h){
        NSData *bytes=[h availableData];if(!bytes.length)return;
        dispatch_async(dispatch_get_main_queue(), ^{
            HexaDelegate *s=weakSelf;if(!s||s.didLoad)return;
            [s.startupBytes appendData:bytes];
            NSData *newline=[@"\n" dataUsingEncoding:NSUTF8StringEncoding];
            NSRange range=[s.startupBytes rangeOfData:newline options:0 range:NSMakeRange(0,s.startupBytes.length)];
            if(range.location==NSNotFound)return;
            NSDictionary *value=[NSJSONSerialization JSONObjectWithData:[s.startupBytes subdataWithRange:NSMakeRange(0,range.location)] options:0 error:nil];
            NSURL *url=[NSURL URLWithString:value[@"url"]];
            if([url.host isEqualToString:@"127.0.0.1"]){s.serverURL=url;s.didLoad=YES;[s.web loadRequest:[NSURLRequest requestWithURL:url]];}
        });
    };
    self.backend.terminationHandler=^(NSTask *t){dispatch_async(dispatch_get_main_queue(), ^{
        HexaDelegate *s=weakSelf;if(!s)return;
        [s.web loadHTMLString:@"<html><body style='font:18px -apple-system;padding:40px'><h2>Connection service stopped</h2><p>If servo power is connected, disconnect it. Relaunch Hexa Calibrate to reconnect.</p></body></html>" baseURL:nil];
    });};
    NSError *failure=nil;
    if(![self.backend launchAndReturnError:&failure]){
        NSAlert *a=[NSAlert new];a.messageText=@"Unable to open Hexa Calibrate";a.informativeText=[NSString stringWithFormat:@"Keep the workspace folder and Python environment in place.\n%@",failure.localizedDescription];[a runModal];
    }
}
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))decision {
    NSURL *u=action.request.URL;
    BOOL local=[u.host isEqualToString:@"127.0.0.1"]&&[u.port isEqualToNumber:self.serverURL.port];
    decision(local||[u.absoluteString isEqualToString:@"about:blank"]?WKNavigationActionPolicyAllow:WKNavigationActionPolicyCancel);
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {return YES;}
- (void)applicationWillTerminate:(NSNotification *)notification {self.backend.terminationHandler=nil;if(self.backend.running)[self.backend terminate];}
- (void)showAbout:(id)sender {NSAlert *a=[NSAlert new];a.messageText=@"Hexa Calibrate 1.0";a.informativeText=@"Local ESP32 + PCA9685 calibration workbench.\nIndividual calibration and a five-second all-neutral check. Stop disables PWM, not electrical power.";[a runModal];}
@end
int main(int argc,const char *argv[]) {
    @autoreleasepool {NSApplication *app=[NSApplication sharedApplication];[app setActivationPolicy:NSApplicationActivationPolicyRegular];HexaDelegate *delegate=[HexaDelegate new];app.delegate=delegate;[app run];}return 0;
}
