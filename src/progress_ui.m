#import <Cocoa/Cocoa.h>
#import <Foundation/Foundation.h>
#include <unistd.h>

@interface ProgressHUDDelegate : NSObject <NSApplicationDelegate>
@property (nonatomic, strong) NSWindow *window;
@property (nonatomic, strong) NSTextField *titleLabel;
@property (nonatomic, strong) NSTextField *percentLabel;
@property (nonatomic, strong) NSTextField *detailLabel;
@property (nonatomic, strong) NSProgressIndicator *progressBar;
@property (nonatomic, strong) NSButton *closeButton;
@property (nonatomic, assign) BOOL isInErrorState;
@property (nonatomic, assign) BOOL isDoneScheduled;
@end

@implementation ProgressHUDDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [self setupWindow];
    [NSApp activateIgnoringOtherApps:YES];
    [self.window makeKeyAndOrderFront:nil];
    [self startReadingStdin];
}

- (void)setupWindow {
    CGFloat width = 460.0;
    CGFloat height = 168.0;

    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, width, height)
                                              styleMask:NSWindowStyleMaskTitled
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.title = @"万智牌竞技场 · 自动汉化更新";
    self.window.releasedWhenClosed = NO;
    self.window.level = NSFloatingWindowLevel;
    self.window.movableByWindowBackground = YES;
    [self.window center];

    NSView *content = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, width, height)];
    self.window.contentView = content;

    self.titleLabel = [NSTextField labelWithString:@"正在准备更新汉化..."];
    self.titleLabel.font = [NSFont systemFontOfSize:15 weight:NSFontWeightSemibold];
    self.titleLabel.textColor = [NSColor labelColor];
    self.titleLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    self.titleLabel.frame = NSMakeRect(24, 120, 350, 22);
    [content addSubview:self.titleLabel];

    self.percentLabel = [NSTextField labelWithString:@"0%"];
    self.percentLabel.font = [NSFont monospacedDigitSystemFontOfSize:13 weight:NSFontWeightMedium];
    self.percentLabel.textColor = [NSColor secondaryLabelColor];
    self.percentLabel.alignment = NSTextAlignmentRight;
    self.percentLabel.frame = NSMakeRect(380, 120, 56, 20);
    [content addSubview:self.percentLabel];

    self.progressBar = [[NSProgressIndicator alloc] initWithFrame:NSMakeRect(24, 92, 412, 18)];
    self.progressBar.style = NSProgressIndicatorStyleBar;
    self.progressBar.indeterminate = NO;
    self.progressBar.minValue = 0.0;
    self.progressBar.maxValue = 100.0;
    self.progressBar.doubleValue = 0.0;
    self.progressBar.usesThreadedAnimation = YES;
    [content addSubview:self.progressBar];

    self.detailLabel = [NSTextField wrappingLabelWithString:@"正在连接汉化服务与检查本地游戏文件..."];
    self.detailLabel.font = [NSFont systemFontOfSize:12];
    self.detailLabel.textColor = [NSColor secondaryLabelColor];
    self.detailLabel.maximumNumberOfLines = 2;
    self.detailLabel.frame = NSMakeRect(24, 38, 412, 42);
    [content addSubview:self.detailLabel];

    self.closeButton = [NSButton buttonWithTitle:@"关闭" target:self action:@selector(onCloseClicked:)];
    self.closeButton.bezelStyle = NSBezelStyleRounded;
    self.closeButton.keyEquivalent = @"\r";
    self.closeButton.frame = NSMakeRect(356, 14, 80, 28);
    self.closeButton.hidden = YES;
    [content addSubview:self.closeButton];
}

- (void)onCloseClicked:(id)sender {
    exit(self.isInErrorState ? 1 : 0);
}

- (void)startReadingStdin {
    dispatch_queue_t q = dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0);
    dispatch_async(q, ^{
        NSMutableData *buffer = [NSMutableData data];
        uint8_t chunk[4096];
        while (1) {
            ssize_t n = read(STDIN_FILENO, chunk, sizeof(chunk));
            if (n <= 0) {
                break;
            }
            [buffer appendBytes:chunk length:(NSUInteger)n];
            while (1) {
                NSRange nl = [buffer rangeOfData:[NSData dataWithBytes:"\n" length:1]
                                         options:0
                                           range:NSMakeRange(0, buffer.length)];
                if (nl.location == NSNotFound) {
                    break;
                }
                NSData *lineData = [buffer subdataWithRange:NSMakeRange(0, nl.location)];
                [buffer replaceBytesInRange:NSMakeRange(0, nl.location + 1) withBytes:NULL length:0];
                [self handleLineData:lineData];
            }
        }
        if (buffer.length > 0) {
            [self handleLineData:buffer];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!self.isInErrorState && !self.isDoneScheduled) {
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.3 * NSEC_PER_SEC)),
                               dispatch_get_main_queue(), ^{
                                   [NSApp terminate:nil];
                               });
            }
        });
    });
}

- (void)handleLineData:(NSData *)data {
    if (data.length == 0) {
        return;
    }
    NSError *err = nil;
    id parsed = [NSJSONSerialization JSONObjectWithData:data options:0 error:&err];
    if (err || ![parsed isKindOfClass:[NSDictionary class]]) {
        return;
    }
    NSDictionary *obj = (NSDictionary *)parsed;
    NSString *title = [obj[@"title"] isKindOfClass:[NSString class]] ? obj[@"title"] : nil;
    NSString *detail = [obj[@"detail"] isKindOfClass:[NSString class]] ? obj[@"detail"] : nil;
    NSNumber *percentNum = [obj[@"percent"] isKindOfClass:[NSNumber class]] ? obj[@"percent"] : nil;
    BOOL indeterminate = [obj[@"indeterminate"] respondsToSelector:@selector(boolValue)] ? [obj[@"indeterminate"] boolValue] : NO;
    BOOL done = [obj[@"done"] respondsToSelector:@selector(boolValue)] ? [obj[@"done"] boolValue] : NO;
    BOOL isError = [obj[@"error"] respondsToSelector:@selector(boolValue)] ? [obj[@"error"] boolValue] : NO;

    dispatch_async(dispatch_get_main_queue(), ^{
        if (title) {
            self.titleLabel.stringValue = title;
        }
        if (detail) {
            self.detailLabel.stringValue = detail;
        }
        if (isError) {
            self.isInErrorState = YES;
            self.progressBar.indeterminate = NO;
            [self.progressBar stopAnimation:nil];
            self.titleLabel.textColor = [NSColor systemRedColor];
            self.detailLabel.frame = NSMakeRect(24, 48, 412, 36);
            self.closeButton.hidden = NO;
            [NSApp activateIgnoringOtherApps:YES];
            return;
        }
        if (indeterminate) {
            if (!self.progressBar.indeterminate) {
                self.progressBar.indeterminate = YES;
                [self.progressBar startAnimation:nil];
            }
            self.percentLabel.stringValue = @"...";
        } else if (percentNum != nil) {
            if (self.progressBar.indeterminate) {
                [self.progressBar stopAnimation:nil];
                self.progressBar.indeterminate = NO;
            }
            double pct = percentNum.doubleValue;
            if (pct < 0.0) pct = 0.0;
            if (pct > 100.0) pct = 100.0;
            self.progressBar.doubleValue = pct;
            self.percentLabel.stringValue = [NSString stringWithFormat:@"%d%%", (int)llround(pct)];
        }
        if (done) {
            self.isDoneScheduled = YES;
            [self.progressBar stopAnimation:nil];
            self.progressBar.indeterminate = NO;
            self.progressBar.doubleValue = 100.0;
            self.percentLabel.stringValue = @"100%";
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(2.0 * NSEC_PER_SEC)),
                           dispatch_get_main_queue(), ^{
                               [NSApp terminate:nil];
                           });
        }
    });
}

@end

int main(int argc, const char *argv[]) {
    (void)argc;
    (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        ProgressHUDDelegate *delegate = [[ProgressHUDDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
