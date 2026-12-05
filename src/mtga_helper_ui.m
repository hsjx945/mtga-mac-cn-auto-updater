#import <Cocoa/Cocoa.h>
#import <Foundation/Foundation.h>

static NSColor *ColorFromHex(uint32_t rgb, CGFloat alpha) {
    return [NSColor colorWithSRGBRed:((rgb >> 16) & 0xFF) / 255.0
                              green:((rgb >> 8) & 0xFF) / 255.0
                               blue:(rgb & 0xFF) / 255.0
                              alpha:alpha];
}

static NSColor *ColorForStatCmp(NSString *cmp) {
    if ([cmp isEqualToString:@"good"]) {
        return ColorFromHex(0x4ADE80, 1.0);
    }
    if ([cmp isEqualToString:@"bad"]) {
        return ColorFromHex(0xF87171, 1.0);
    }
    return ColorFromHex(0xD1D5DB, 1.0);
}

static NSColor *ColorForRarity(NSInteger rarity) {
    switch (rarity) {
        case 5: return ColorFromHex(0xFF8C24, 1.0);  // Mythic
        case 4: return ColorFromHex(0xE5C158, 1.0);  // Rare
        case 3: return ColorFromHex(0xB8C7D9, 1.0);  // Uncommon
        case 2: return ColorFromHex(0x9CA3AF, 1.0);  // Common
        default: return ColorFromHex(0x9CA3AF, 1.0);
    }
}

@interface DraftPanelDelegate : NSObject <NSApplicationDelegate, NSTableViewDataSource, NSTableViewDelegate, NSWindowDelegate>
@property (nonatomic, strong) NSStatusItem *statusItem;
@property (nonatomic, strong) NSMenuItem *detailedLogsItem;
@property (nonatomic, strong) NSMenuItem *cardMetaItem;
@property (nonatomic, strong) NSMenuItem *cardMemoItem;
@property (nonatomic, strong) NSMenuItem *draftOverlayItem;
@property (nonatomic, strong) NSMenuItem *draftAdvancedItem;
@property (nonatomic, strong) NSMenuItem *alwaysPremierItem;
@property (nonatomic, strong) NSMenuItem *checkDisconnectItem;
@property (nonatomic, strong) NSMenu *skillMenu;
@property (nonatomic, strong) NSMenu *minGamesMenu;

@property (nonatomic, strong) NSPanel *overlayPanel;
@property (nonatomic, strong) NSTextField *titleLabel;
@property (nonatomic, strong) NSTextField *colorBadgeLabel;
@property (nonatomic, strong) NSPopUpButton *colorFilterPopup;
@property (nonatomic, strong) NSTextField *warningLabel;
@property (nonatomic, strong) NSScrollView *tableScroll;
@property (nonatomic, strong) NSTableView *tableView;
@property (nonatomic, strong) NSTextField *footerLabel;

@property (nonatomic, strong) NSTask *daemonTask;
@property (nonatomic, strong) NSFileHandle *daemonStdin;
@property (nonatomic, strong) NSMutableData *stdoutBuffer;
@property (nonatomic, assign) BOOL terminating;

@property (nonatomic, strong) NSMutableDictionary *config;
@property (nonatomic, assign) NSInteger detailedLogsState; // -1 unknown, 0 disabled, 1 enabled
@property (nonatomic, strong) NSArray<NSDictionary *> *cards;
@property (nonatomic, strong) NSDictionary *lastPackPayload;
@end

@implementation DraftPanelDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    self.config = [@{
        @"show_card_meta": @YES,
        @"show_card_memo": @NO,
        @"draft_overlay_enabled": @YES,
        @"draft_advanced_rating": @YES,
        @"draft_always_premier": @YES,
        @"draft_user_skill_level": @"all",
        @"draft_min_games": @200,
        @"check_disconnection": @YES,
    } mutableCopy];
    self.detailedLogsState = -1;
    self.cards = @[];
    self.stdoutBuffer = [NSMutableData data];

    [self setupStatusBarMenu];
    [self setupOverlayPanel];
    [self launchPythonDaemon];
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    (void)notification;
    self.terminating = YES;
    if (self.daemonTask && self.daemonTask.isRunning) {
        [self.daemonTask terminate];
    }
}

#pragma mark - Menu Bar

- (NSMenuItem *)makeToggleItem:(NSString *)title key:(NSString *)key action:(SEL)sel {
    NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:sel keyEquivalent:@""];
    item.target = self;
    item.representedObject = key;
    return item;
}

- (void)setupStatusBarMenu {
    self.statusItem = [[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength];
    self.statusItem.button.title = @"MTGA汉化";
    self.statusItem.button.toolTip = @"万智牌：竞技场 简体中文助手";

    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"MTGA 简体中文助手"];

    NSMenuItem *hdr = [[NSMenuItem alloc] initWithTitle:@"MTGA 简体中文助手 v1.1.2" action:nil keyEquivalent:@""];
    hdr.enabled = NO;
    [menu addItem:hdr];

    self.detailedLogsItem = [[NSMenuItem alloc] initWithTitle:@"详细日志状态：检测中..." action:nil keyEquivalent:@""];
    self.detailedLogsItem.enabled = NO;
    [menu addItem:self.detailedLogsItem];

    [menu addItem:[NSMenuItem separatorItem]];

    self.cardMetaItem = [self makeToggleItem:@"牌面显示系列 / 稀有度 / 编号" key:@"show_card_meta" action:@selector(onToggleConfig:)];
    [menu addItem:self.cardMetaItem];

    self.cardMemoItem = [self makeToggleItem:@"牌面显示自定义备注 (memo.json)" key:@"show_card_memo" action:@selector(onToggleConfig:)];
    [menu addItem:self.cardMemoItem];

    NSMenuItem *editMemo = [[NSMenuItem alloc] initWithTitle:@"编辑自定义备注 (memo.json)..." action:@selector(onOpenMemo:) keyEquivalent:@""];
    editMemo.target = self;
    [menu addItem:editMemo];

    [menu addItem:[NSMenuItem separatorItem]];

    self.draftOverlayItem = [self makeToggleItem:@"17Lands 轮抽评分悬浮窗" key:@"draft_overlay_enabled" action:@selector(onToggleConfig:)];
    [menu addItem:self.draftOverlayItem];

    self.draftAdvancedItem = [self makeToggleItem:@"高级轮抽评分（含色组推断与胜率对比）" key:@"draft_advanced_rating" action:@selector(onToggleConfig:)];
    [menu addItem:self.draftAdvancedItem];

    self.alwaysPremierItem = [self makeToggleItem:@"快抓强制使用真人轮抓数据" key:@"draft_always_premier" action:@selector(onToggleConfig:)];
    [menu addItem:self.alwaysPremierItem];

    NSMenuItem *skillRoot = [[NSMenuItem alloc] initWithTitle:@"17Lands 玩家分段" action:nil keyEquivalent:@""];
    self.skillMenu = [[NSMenu alloc] initWithTitle:@"玩家分段"];
    NSArray *skillSpecs = @[
        @[@"全部玩家", @"all"],
        @[@"高分段 (Top)", @"top"],
        @[@"中分段 (Middle)", @"middle"],
        @[@"低分段 (Bottom)", @"bottom"],
    ];
    for (NSArray *spec in skillSpecs) {
        NSMenuItem *it = [[NSMenuItem alloc] initWithTitle:spec[0] action:@selector(onSelectSkillLevel:) keyEquivalent:@""];
        it.target = self;
        it.representedObject = spec[1];
        [self.skillMenu addItem:it];
    }
    skillRoot.submenu = self.skillMenu;
    [menu addItem:skillRoot];

    NSMenuItem *gamesRoot = [[NSMenuItem alloc] initWithTitle:@"样本量最低阈值" action:nil keyEquivalent:@""];
    self.minGamesMenu = [[NSMenu alloc] initWithTitle:@"样本量阈值"];
    NSArray *gameSpecs = @[
        @[@"不过滤 (0 局)", @0],
        @[@"100 局", @100],
        @[@"200 局（默认）", @200],
        @[@"500 局", @500],
    ];
    for (NSArray *spec in gameSpecs) {
        NSMenuItem *it = [[NSMenuItem alloc] initWithTitle:spec[0] action:@selector(onSelectMinGames:) keyEquivalent:@""];
        it.target = self;
        it.representedObject = spec[1];
        [self.minGamesMenu addItem:it];
    }
    gamesRoot.submenu = self.minGamesMenu;
    [menu addItem:gamesRoot];

    NSMenuItem *toggleOverlay = [[NSMenuItem alloc] initWithTitle:@"显示 / 隐藏轮抽悬浮窗" action:@selector(onToggleOverlayVisibility:) keyEquivalent:@""];
    toggleOverlay.target = self;
    [menu addItem:toggleOverlay];

    NSMenuItem *previewOverlay = [[NSMenuItem alloc] initWithTitle:@"预览轮抽评分悬浮窗（示例包）" action:@selector(onPreviewDraft:) keyEquivalent:@""];
    previewOverlay.target = self;
    [menu addItem:previewOverlay];

    [menu addItem:[NSMenuItem separatorItem]];

    NSMenuItem *toEn = [[NSMenuItem alloc] initWithTitle:@"剪贴板卡表：中文 → 英文" action:@selector(onConvertDeckToEn:) keyEquivalent:@""];
    toEn.target = self;
    [menu addItem:toEn];

    NSMenuItem *toZh = [[NSMenuItem alloc] initWithTitle:@"剪贴板卡表：英文 → 中文" action:@selector(onConvertDeckToZh:) keyEquivalent:@""];
    toZh.target = self;
    [menu addItem:toZh];

    [menu addItem:[NSMenuItem separatorItem]];

    self.checkDisconnectItem = [self makeToggleItem:@"对局掉线检测弹窗提示" key:@"check_disconnection" action:@selector(onToggleConfig:)];
    [menu addItem:self.checkDisconnectItem];

    [menu addItem:[NSMenuItem separatorItem]];

    NSMenuItem *chkUpd = [[NSMenuItem alloc] initWithTitle:@"立即检查汉化更新" action:@selector(onCheckUpdate:) keyEquivalent:@""];
    chkUpd.target = self;
    [menu addItem:chkUpd];

    NSMenuItem *openDir = [[NSMenuItem alloc] initWithTitle:@"打开配置与日志目录" action:@selector(onOpenLogs:) keyEquivalent:@""];
    openDir.target = self;
    [menu addItem:openDir];

    NSMenuItem *quitItem = [[NSMenuItem alloc] initWithTitle:@"退出菜单栏助手" action:@selector(onQuit:) keyEquivalent:@"q"];
    quitItem.target = self;
    [menu addItem:quitItem];

    self.statusItem.menu = menu;
    [self syncMenuCheckmarks];
}

- (void)syncMenuCheckmarks {
    self.cardMetaItem.state = [self.config[@"show_card_meta"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    self.cardMemoItem.state = [self.config[@"show_card_memo"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    self.draftOverlayItem.state = [self.config[@"draft_overlay_enabled"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    self.draftAdvancedItem.state = [self.config[@"draft_advanced_rating"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    self.alwaysPremierItem.state = [self.config[@"draft_always_premier"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    self.checkDisconnectItem.state = [self.config[@"check_disconnection"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;

    NSString *skill = [self.config[@"draft_user_skill_level"] isKindOfClass:[NSString class]] ? self.config[@"draft_user_skill_level"] : @"all";
    for (NSMenuItem *it in self.skillMenu.itemArray) {
        it.state = [[it.representedObject description] isEqualToString:skill] ? NSControlStateValueOn : NSControlStateValueOff;
    }

    NSInteger minGames = [self.config[@"draft_min_games"] integerValue];
    for (NSMenuItem *it in self.minGamesMenu.itemArray) {
        it.state = ([it.representedObject integerValue] == minGames) ? NSControlStateValueOn : NSControlStateValueOff;
    }

    if (self.detailedLogsState == 1) {
        self.detailedLogsItem.title = @"详细日志状态：已开启（支持轮抽追踪）";
    } else if (self.detailedLogsState == 0) {
        self.detailedLogsItem.title = @"详细日志：未开启（请在游戏设置→账号开启）";
    } else {
        self.detailedLogsItem.title = @"详细日志状态：等待游戏启动日志";
    }
}

#pragma mark - Overlay Panel UI

- (void)setupOverlayPanel {
    NSScreen *scr = [NSScreen mainScreen];
    NSRect vf = scr ? scr.visibleFrame : NSMakeRect(0, 0, 1440, 900);
    CGFloat w = 640.0;
    CGFloat h = 440.0;
    NSRect frame = NSMakeRect(NSMaxX(vf) - w - 24.0, NSMinY(vf) + (NSHeight(vf) - h) * 0.5, w, h);

    NSUInteger mask = NSWindowStyleMaskNonactivatingPanel
                    | NSWindowStyleMaskTitled
                    | NSWindowStyleMaskClosable
                    | NSWindowStyleMaskResizable
                    | NSWindowStyleMaskUtilityWindow;

    self.overlayPanel = [[NSPanel alloc] initWithContentRect:frame
                                                   styleMask:mask
                                                     backing:NSBackingStoreBuffered
                                                       defer:NO];
    self.overlayPanel.title = @"17Lands 轮抽评分助手";
    self.overlayPanel.level = NSFloatingWindowLevel;
    self.overlayPanel.hidesOnDeactivate = NO;
    self.overlayPanel.releasedWhenClosed = NO;
    self.overlayPanel.minSize = NSMakeSize(520.0, 300.0);
    self.overlayPanel.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.overlayPanel.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    self.overlayPanel.delegate = self;

    NSVisualEffectView *bg = [[NSVisualEffectView alloc] initWithFrame:NSMakeRect(0, 0, w, h)];
    bg.material = NSVisualEffectMaterialHUDWindow;
    bg.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    bg.state = NSVisualEffectStateActive;
    bg.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.overlayPanel.contentView = bg;

    // Header title & color badge
    self.titleLabel = [NSTextField labelWithString:@"等待进入轮抽选牌..."];
    self.titleLabel.font = [NSFont systemFontOfSize:14 weight:NSFontWeightSemibold];
    self.titleLabel.textColor = [NSColor whiteColor];
    self.titleLabel.translatesAutoresizingMaskIntoConstraints = NO;
    [bg addSubview:self.titleLabel];

    self.colorBadgeLabel = [NSTextField labelWithString:@"全色组统计"];
    self.colorBadgeLabel.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightRegular];
    self.colorBadgeLabel.textColor = ColorFromHex(0x93C5FD, 1.0);
    self.colorBadgeLabel.translatesAutoresizingMaskIntoConstraints = NO;
    [bg addSubview:self.colorBadgeLabel];

    self.colorFilterPopup = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    self.colorFilterPopup.translatesAutoresizingMaskIntoConstraints = NO;
    self.colorFilterPopup.controlSize = NSControlSizeSmall;
    self.colorFilterPopup.font = [NSFont systemFontOfSize:11.5];
    NSArray *colorOptions = @[
        @[@"自动推断色组", @"AUTO"],
        @[@"全色组", @"ALL"],
        @[@"WU 蓝白", @"WU"],
        @[@"WB 黑白", @"WB"],
        @[@"WR 红白", @"WR"],
        @[@"WG 绿白", @"WG"],
        @[@"UB 蓝黑", @"UB"],
        @[@"UR 红蓝", @"UR"],
        @[@"UG 蓝绿", @"UG"],
        @[@"BR 红黑", @"BR"],
        @[@"BG 黑绿", @"BG"],
        @[@"RG 红绿", @"RG"],
    ];
    for (NSArray *opt in colorOptions) {
        [self.colorFilterPopup addItemWithTitle:opt[0]];
        self.colorFilterPopup.lastItem.representedObject = opt[1];
    }
    self.colorFilterPopup.target = self;
    self.colorFilterPopup.action = @selector(onColorFilterChanged:);
    [bg addSubview:self.colorFilterPopup];

    self.warningLabel = [NSTextField wrappingLabelWithString:@""];
    self.warningLabel.font = [NSFont systemFontOfSize:11.5];
    self.warningLabel.textColor = ColorFromHex(0xFBBF24, 1.0);
    self.warningLabel.translatesAutoresizingMaskIntoConstraints = NO;
    self.warningLabel.hidden = YES;
    [bg addSubview:self.warningLabel];

    // Table View
    self.tableView = [[NSTableView alloc] initWithFrame:NSZeroRect];
    self.tableView.delegate = self;
    self.tableView.dataSource = self;
    self.tableView.rowHeight = 26.0;
    self.tableView.backgroundColor = [NSColor clearColor];
    self.tableView.usesAlternatingRowBackgroundColors = NO;
    self.tableView.gridStyleMask = NSTableViewSolidHorizontalGridLineMask;
    self.tableView.gridColor = ColorFromHex(0x374151, 0.45);
    self.tableView.selectionHighlightStyle = NSTableViewSelectionHighlightStyleRegular;

    NSArray *cols = @[
        @[@"zh_name", @"卡牌名称", @200],
        @[@"rarity", @"稀有度", @62],
        @[@"colors", @"颜色", @44],
        @[@"gihwr", @"起手/抓到胜率 (GIHWR)", @148],
        @[@"iwd", @"提升 (IWD)", @74],
        @[@"ata", @"平均抓位", @64],
    ];
    for (NSArray *spec in cols) {
        NSTableColumn *col = [[NSTableColumn alloc] initWithIdentifier:spec[0]];
        col.title = spec[1];
        col.width = [spec[2] doubleValue];
        col.minWidth = 40.0;
        col.resizingMask = NSTableColumnAutoresizingMask | NSTableColumnUserResizingMask;
        [self.tableView addTableColumn:col];
    }

    self.tableScroll = [[NSScrollView alloc] initWithFrame:NSZeroRect];
    self.tableScroll.translatesAutoresizingMaskIntoConstraints = NO;
    self.tableScroll.documentView = self.tableView;
    self.tableScroll.hasVerticalScroller = YES;
    self.tableScroll.drawsBackground = NO;
    self.tableScroll.borderType = NSBezelBorder;
    [bg addSubview:self.tableScroll];

    self.footerLabel = [NSTextField wrappingLabelWithString:@"数据来源: 17Lands.com | 点击任意卡牌行可查看英文卡名、系列编号与自定义备注"];
    self.footerLabel.font = [NSFont systemFontOfSize:11.5];
    self.footerLabel.textColor = ColorFromHex(0xD1D5DB, 1.0);
    self.footerLabel.maximumNumberOfLines = 2;
    self.footerLabel.translatesAutoresizingMaskIntoConstraints = NO;
    [bg addSubview:self.footerLabel];

    [NSLayoutConstraint activateConstraints:@[
        [self.titleLabel.topAnchor constraintEqualToAnchor:bg.topAnchor constant:12.0],
        [self.titleLabel.leadingAnchor constraintEqualToAnchor:bg.leadingAnchor constant:14.0],

        [self.colorFilterPopup.centerYAnchor constraintEqualToAnchor:self.titleLabel.centerYAnchor],
        [self.colorFilterPopup.trailingAnchor constraintEqualToAnchor:bg.trailingAnchor constant:-14.0],
        [self.colorFilterPopup.widthAnchor constraintEqualToConstant:124.0],
        [self.titleLabel.trailingAnchor constraintLessThanOrEqualToAnchor:self.colorFilterPopup.leadingAnchor constant:-10.0],

        [self.colorBadgeLabel.topAnchor constraintEqualToAnchor:self.titleLabel.bottomAnchor constant:2.0],
        [self.colorBadgeLabel.leadingAnchor constraintEqualToAnchor:bg.leadingAnchor constant:14.0],
        [self.colorBadgeLabel.trailingAnchor constraintEqualToAnchor:bg.trailingAnchor constant:-14.0],

        [self.warningLabel.topAnchor constraintEqualToAnchor:self.colorBadgeLabel.bottomAnchor constant:4.0],
        [self.warningLabel.leadingAnchor constraintEqualToAnchor:bg.leadingAnchor constant:14.0],
        [self.warningLabel.trailingAnchor constraintEqualToAnchor:bg.trailingAnchor constant:-14.0],

        [self.tableScroll.topAnchor constraintEqualToAnchor:self.warningLabel.bottomAnchor constant:6.0],
        [self.tableScroll.leadingAnchor constraintEqualToAnchor:bg.leadingAnchor constant:12.0],
        [self.tableScroll.trailingAnchor constraintEqualToAnchor:bg.trailingAnchor constant:-12.0],
        [self.tableScroll.bottomAnchor constraintEqualToAnchor:self.footerLabel.topAnchor constant:-8.0],

        [self.footerLabel.leadingAnchor constraintEqualToAnchor:bg.leadingAnchor constant:14.0],
        [self.footerLabel.trailingAnchor constraintEqualToAnchor:bg.trailingAnchor constant:-14.0],
        [self.footerLabel.bottomAnchor constraintEqualToAnchor:bg.bottomAnchor constant:-10.0],
        [self.footerLabel.heightAnchor constraintGreaterThanOrEqualToConstant:30.0],
    ]];
}

#pragma mark - NSTableViewDataSource & Delegate

- (NSInteger)numberOfRowsInTableView:(NSTableView *)tableView {
    (void)tableView;
    return (NSInteger)self.cards.count;
}

- (NSView *)tableView:(NSTableView *)tableView viewForTableColumn:(NSTableColumn *)tableColumn row:(NSInteger)row {
    NSString *ident = tableColumn.identifier;
    NSTextField *cell = [tableView makeViewWithIdentifier:ident owner:self];
    if (!cell) {
        cell = [NSTextField labelWithString:@""];
        cell.identifier = ident;
        cell.lineBreakMode = NSLineBreakByTruncatingTail;
        cell.font = [NSFont systemFontOfSize:12.5];
    }

    if (row < 0 || row >= (NSInteger)self.cards.count) {
        cell.stringValue = @"";
        return cell;
    }

    NSDictionary *card = self.cards[(NSUInteger)row];
    NSString *memo = [card[@"memo"] isKindOfClass:[NSString class]] ? card[@"memo"] : @"";
    BOOL hasMemo = memo.length > 0;

    if ([ident isEqualToString:@"zh_name"]) {
        NSString *nm = [card[@"zh_name"] isKindOfClass:[NSString class]] ? card[@"zh_name"] : @"";
        cell.stringValue = hasMemo ? [NSString stringWithFormat:@"📝 %@", nm] : nm;
        cell.textColor = [NSColor whiteColor];
        cell.font = [NSFont systemFontOfSize:12.5 weight:NSFontWeightMedium];
        cell.alignment = NSTextAlignmentLeft;
    } else if ([ident isEqualToString:@"rarity"]) {
        NSInteger rar = [card[@"rarity"] integerValue];
        cell.stringValue = [card[@"rarity_short"] isKindOfClass:[NSString class]] ? card[@"rarity_short"] : @"?";
        cell.textColor = ColorForRarity(rar);
        cell.alignment = NSTextAlignmentCenter;
    } else if ([ident isEqualToString:@"colors"]) {
        cell.stringValue = [card[@"colors"] isKindOfClass:[NSString class]] ? card[@"colors"] : @"-";
        cell.textColor = ColorFromHex(0xE5E7EB, 1.0);
        cell.alignment = NSTextAlignmentCenter;
    } else if ([ident isEqualToString:@"gihwr"]) {
        NSString *ovStr = [card[@"gihwr_str"] isKindOfClass:[NSString class]] ? card[@"gihwr_str"] : @"暂无";
        NSString *pairStr = [card[@"pair_gihwr_str"] isKindOfClass:[NSString class]] ? card[@"pair_gihwr_str"] : @"";
        NSString *ovCmp = [card[@"gihwr_cmp"] isKindOfClass:[NSString class]] ? card[@"gihwr_cmp"] : @"neutral";
        NSString *pairCmp = [card[@"pair_gihwr_cmp"] isKindOfClass:[NSString class]] ? card[@"pair_gihwr_cmp"] : @"neutral";
        if (pairStr.length > 0) {
            cell.stringValue = [NSString stringWithFormat:@"%@ / %@", ovStr, pairStr];
            cell.textColor = ColorForStatCmp(pairCmp);
        } else {
            cell.stringValue = ovStr;
            cell.textColor = ColorForStatCmp(ovCmp);
        }
        cell.font = [NSFont monospacedDigitSystemFontOfSize:12.5 weight:NSFontWeightMedium];
        cell.alignment = NSTextAlignmentRight;
    } else if ([ident isEqualToString:@"iwd"]) {
        cell.stringValue = [card[@"iwd_str"] isKindOfClass:[NSString class]] ? card[@"iwd_str"] : @"-";
        NSString *cmp = [card[@"iwd_cmp"] isKindOfClass:[NSString class]] ? card[@"iwd_cmp"] : @"neutral";
        cell.textColor = ColorForStatCmp(cmp);
        cell.font = [NSFont monospacedDigitSystemFontOfSize:12.5 weight:NSFontWeightRegular];
        cell.alignment = NSTextAlignmentRight;
    } else if ([ident isEqualToString:@"ata"]) {
        cell.stringValue = [card[@"ata_str"] isKindOfClass:[NSString class]] ? card[@"ata_str"] : @"-";
        NSString *cmp = [card[@"ata_cmp"] isKindOfClass:[NSString class]] ? card[@"ata_cmp"] : @"neutral";
        cell.textColor = ColorForStatCmp(cmp);
        cell.font = [NSFont monospacedDigitSystemFontOfSize:12.5 weight:NSFontWeightRegular];
        cell.alignment = NSTextAlignmentRight;
    }

    return cell;
}

- (void)tableViewSelectionDidChange:(NSNotification *)notification {
    (void)notification;
    [self updateFooterForSelectedRow];
}

- (void)updateFooterForSelectedRow {
    NSInteger row = self.tableView.selectedRow;
    NSString *baseline = [self.lastPackPayload[@"baseline_str"] isKindOfClass:[NSString class]]
                             ? self.lastPackPayload[@"baseline_str"]
                             : @"数据来源: 17Lands.com";
    if (row >= 0 && row < (NSInteger)self.cards.count) {
        NSDictionary *card = self.cards[(NSUInteger)row];
        NSString *en = card[@"en_name"] ?: @"";
        NSString *exp = card[@"expansion"] ?: @"";
        NSString *num = card[@"collector_number"] ?: @"";
        NSInteger games = [card[@"games"] integerValue];
        NSString *memo = [card[@"memo"] isKindOfClass:[NSString class]] ? card[@"memo"] : @"";
        if (memo.length > 0) {
            self.footerLabel.stringValue = [NSString stringWithFormat:@"%@ [%@ #%@] · 样本 %ld 局\n📝 备注：%@",
                                            en, exp, num, (long)games, memo];
        } else {
            self.footerLabel.stringValue = [NSString stringWithFormat:@"%@ [%@ #%@] · 样本 %ld 局\n%@",
                                            en, exp, num, (long)games, baseline];
        }
    } else {
        self.footerLabel.stringValue = [NSString stringWithFormat:@"%@\n点击任意行可查看英文卡名、系列编号与备注", baseline];
    }
}

#pragma mark - Python Daemon IPC

- (void)launchPythonDaemon {
    NSString *appDir = [[NSBundle mainBundle].bundlePath stringByDeletingLastPathComponent];
    NSString *rootDir = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/MTGA_CN_AutoUpdater"];
    NSString *pyBin = [rootDir stringByAppendingPathComponent:@"venv/bin/python"];
    NSString *script = [rootDir stringByAppendingPathComponent:@"mtga_assistant.py"];
    if (![[NSFileManager defaultManager] isExecutableFileAtPath:pyBin]) {
        pyBin = [appDir stringByAppendingPathComponent:@"venv/bin/python"];
        script = [appDir stringByAppendingPathComponent:@"mtga_assistant.py"];
    }

    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:pyBin];
    task.arguments = @[script, @"daemon"];

    NSPipe *inPipe = [NSPipe pipe];
    NSPipe *outPipe = [NSPipe pipe];
    task.standardInput = inPipe;
    task.standardOutput = outPipe;
    task.standardError = [NSFileHandle fileHandleWithNullDevice];

    self.daemonStdin = inPipe.fileHandleForWriting;
    self.daemonTask = task;

    __weak typeof(self) weakSelf = self;
    outPipe.fileHandleForReading.readabilityHandler = ^(NSFileHandle *handle) {
        NSData *chunk = handle.availableData;
        if (chunk.length == 0) {
            handle.readabilityHandler = nil;
            return;
        }
        [weakSelf consumeStdoutData:chunk];
    };

    task.terminationHandler = ^(NSTask *t) {
        (void)t;
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(self) strongSelf = weakSelf;
            if (!strongSelf || strongSelf.terminating) {
                return;
            }
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(3.0 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
                if (!strongSelf.terminating) {
                    [strongSelf launchPythonDaemon];
                }
            });
        });
    };

    NSError *err = nil;
    if ([task launchAndReturnError:&err]) {
        [self sendCommand:@{@"cmd": @"get_state"}];
    } else {
        NSLog(@"Failed to launch mtga_assistant.py: %@", err);
    }
}

- (void)sendCommand:(NSDictionary *)cmd {
    if (!self.daemonStdin) {
        return;
    }
    NSError *err = nil;
    NSData *json = [NSJSONSerialization dataWithJSONObject:cmd options:0 error:&err];
    if (!json || err) {
        return;
    }
    NSMutableData *line = [json mutableCopy];
    [line appendBytes:"\n" length:1];
    @try {
        [self.daemonStdin writeData:line];
    } @catch (NSException *ex) {
        NSLog(@"Write stdin failed: %@", ex);
    }
}

- (void)consumeStdoutData:(NSData *)chunk {
    @synchronized (self.stdoutBuffer) {
        [self.stdoutBuffer appendData:chunk];
        NSData *nlData = [NSData dataWithBytes:"\n" length:1];
        while (1) {
            NSRange rng = [self.stdoutBuffer rangeOfData:nlData options:0 range:NSMakeRange(0, self.stdoutBuffer.length)];
            if (rng.location == NSNotFound) {
                break;
            }
            NSData *lineData = [self.stdoutBuffer subdataWithRange:NSMakeRange(0, rng.location)];
            [self.stdoutBuffer replaceBytesInRange:NSMakeRange(0, rng.location + 1) withBytes:NULL length:0];
            [self handleDaemonMessage:lineData];
        }
    }
}

- (void)handleDaemonMessage:(NSData *)lineData {
    if (lineData.length == 0) {
        return;
    }
    NSError *err = nil;
    id parsed = [NSJSONSerialization JSONObjectWithData:lineData options:0 error:&err];
    if (err || ![parsed isKindOfClass:[NSDictionary class]]) {
        return;
    }
    NSDictionary *msg = (NSDictionary *)parsed;
    NSString *type = [msg[@"type"] isKindOfClass:[NSString class]] ? msg[@"type"] : @"";

    dispatch_async(dispatch_get_main_queue(), ^{
        if ([type isEqualToString:@"state"]) {
            NSDictionary *cfg = [msg[@"config"] isKindOfClass:[NSDictionary class]] ? msg[@"config"] : nil;
            if (cfg) {
                [self.config addEntriesFromDictionary:cfg];
            }
            id dl = msg[@"detailed_logs_enabled"];
            if (dl && dl != [NSNull null]) {
                self.detailedLogsState = [dl boolValue] ? 1 : 0;
            } else {
                self.detailedLogsState = -1;
            }
            [self syncMenuCheckmarks];
        } else if ([type isEqualToString:@"draft_hide"]) {
            [self.overlayPanel orderOut:nil];
        } else if ([type isEqualToString:@"draft_pack"]) {
            [self renderDraftPack:msg];
        }
    });
}

- (void)renderDraftPack:(NSDictionary *)msg {
    self.lastPackPayload = msg;
    self.titleLabel.stringValue = [msg[@"title"] isKindOfClass:[NSString class]] ? msg[@"title"] : @"17Lands 轮抽评分";
    self.colorBadgeLabel.stringValue = [msg[@"color_badge"] isKindOfClass:[NSString class]] ? msg[@"color_badge"] : @"";

    NSString *override = [msg[@"color_override"] isKindOfClass:[NSString class]] ? msg[@"color_override"] : @"AUTO";
    for (NSMenuItem *it in self.colorFilterPopup.itemArray) {
        if ([[it.representedObject description] isEqualToString:override]) {
            [self.colorFilterPopup selectItem:it];
            break;
        }
    }

    NSString *warn = [msg[@"warning"] isKindOfClass:[NSString class]] ? msg[@"warning"] : @"";
    if (warn.length > 0) {
        self.warningLabel.stringValue = warn;
        self.warningLabel.hidden = NO;
    } else {
        self.warningLabel.stringValue = @"";
        self.warningLabel.hidden = YES;
    }

    self.cards = [msg[@"cards"] isKindOfClass:[NSArray class]] ? msg[@"cards"] : @[];
    [self.tableView reloadData];
    [self updateFooterForSelectedRow];

    if ([self.config[@"draft_overlay_enabled"] boolValue]) {
        [self.overlayPanel orderFrontRegardless];
    }
}

#pragma mark - Actions

- (void)onToggleConfig:(NSMenuItem *)sender {
    NSString *key = sender.representedObject;
    if (!key) {
        return;
    }
    BOOL nextVal = ![self.config[key] boolValue];
    self.config[key] = @(nextVal);
    [self syncMenuCheckmarks];
    [self sendCommand:@{@"cmd": @"set_config", @"key": key, @"value": @(nextVal)}];
}

- (void)onSelectSkillLevel:(NSMenuItem *)sender {
    NSString *lvl = sender.representedObject ?: @"all";
    self.config[@"draft_user_skill_level"] = lvl;
    [self syncMenuCheckmarks];
    [self sendCommand:@{@"cmd": @"set_config", @"key": @"draft_user_skill_level", @"value": lvl}];
}

- (void)onSelectMinGames:(NSMenuItem *)sender {
    NSNumber *num = sender.representedObject ?: @200;
    self.config[@"draft_min_games"] = num;
    [self syncMenuCheckmarks];
    [self sendCommand:@{@"cmd": @"set_config", @"key": @"draft_min_games", @"value": num}];
}

- (void)onColorFilterChanged:(NSPopUpButton *)sender {
    NSString *code = [sender.selectedItem.representedObject description] ?: @"AUTO";
    [self sendCommand:@{@"cmd": @"set_color_filter", @"colors": code}];
}

- (void)onToggleOverlayVisibility:(id)sender {
    (void)sender;
    if (self.overlayPanel.isVisible) {
        [self.overlayPanel orderOut:nil];
    } else {
        [self.overlayPanel orderFrontRegardless];
    }
}

- (void)onPreviewDraft:(id)sender {
    (void)sender;
    self.config[@"draft_overlay_enabled"] = @YES;
    [self syncMenuCheckmarks];
    [self sendCommand:@{@"cmd": @"set_config", @"key": @"draft_overlay_enabled", @"value": @YES}];
    [self sendCommand:@{@"cmd": @"preview_draft"}];
}

- (void)onConvertDeckToEn:(id)sender {
    (void)sender;
    [self sendCommand:@{@"cmd": @"convert_deck", @"direction": @"to-en"}];
}

- (void)onConvertDeckToZh:(id)sender {
    (void)sender;
    [self sendCommand:@{@"cmd": @"convert_deck", @"direction": @"to-zh"}];
}

- (void)onOpenMemo:(id)sender {
    (void)sender;
    [self sendCommand:@{@"cmd": @"open_memo"}];
}

- (void)onCheckUpdate:(id)sender {
    (void)sender;
    [self sendCommand:@{@"cmd": @"check_update"}];
}

- (void)onOpenLogs:(id)sender {
    [self sendCommand:@{@"cmd": @"open_logs"}];
}

- (void)onQuit:(id)sender {
    (void)sender;
    [NSApp terminate:nil];
}

@end

int main(int argc, const char *argv[]) {
    (void)argc;
    (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        DraftPanelDelegate *delegate = [[DraftPanelDelegate alloc] init];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
