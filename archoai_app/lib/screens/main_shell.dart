import 'package:flutter/material.dart';
import '../config/app_colors.dart';
import '../config/localization.dart';
import '../services/language_service.dart';
import 'dashboard/dashboard_screen.dart';
import 'artifacts/artifacts_screen.dart';
import '../services/artifacts_source.dart';
import '../services/box_readings_service.dart';
import '../services/box_service.dart';
import '../services/spike_data_source.dart';
import 'chat/ai_chat_screen.dart';
import 'profile/profile_screen.dart';

class MainShell extends StatefulWidget {
  const MainShell({
    super.key,
    this.spikeData,
    this.boxService,
    this.boxReadings,
    this.artifactsSource,
  });

  // Data sources of the dashboard and the artifact list; tests pass fakes.
  final SpikeDataSource? spikeData;
  final BoxService? boxService;
  final BoxReadingsSource? boxReadings;
  final ArtifactsSource? artifactsSource;

  @override
  State<MainShell> createState() => _MainShellState();
}

class _MainShellState extends State<MainShell> {
  int _currentIndex = 0;

  // Rebuilt with the index: the dashboard polls its BOX tab only while it is on screen.
  List<Widget> get _screens => [
        DashboardScreen(
          visible: _currentIndex == 0,
          spikeData: widget.spikeData,
          boxService: widget.boxService,
          boxReadings: widget.boxReadings,
        ),
        // Not const: a language change rebuilds this list, and a const screen
        // would be skipped and keep its old texts.
        ArtifactsScreen(artifactsSource: widget.artifactsSource),
        AiChatScreen(),
        ProfileScreen(),
      ];

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: LanguageService.instance,
      builder: (context, _) => _buildShell(),
    );
  }

  Widget _buildShell() {
    return Scaffold(
      // One persistent stack: a key that changes per tab (as the old AnimatedSwitcher
      // had) would rebuild every tab on each switch and throw away their state.
      body: IndexedStack(
        index: _currentIndex,
        children: _screens,
      ),
      bottomNavigationBar: Container(
        decoration: BoxDecoration(
          color: AppColors.surface,
          border: Border(
            top: BorderSide(
              color: AppColors.cardBorder,
              width: 0.5,
            ),
          ),
        ),
        child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _buildNavItem(0, Icons.speed_outlined, Icons.speed_rounded, S.current.dashboard),
                _buildNavItem(1, Icons.inventory_2_outlined, Icons.inventory_2_rounded, S.current.artifacts),
                _buildNavItem(2, Icons.psychology_outlined, Icons.psychology_rounded, S.current.navAi),
                _buildNavItem(3, Icons.person_outline_rounded, Icons.person_rounded, S.current.profile),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildNavItem(int index, IconData icon, IconData activeIcon, String label) {
    final isActive = _currentIndex == index;
    return GestureDetector(
      onTap: () => setState(() => _currentIndex = index),
      behavior: HitTestBehavior.opaque,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            AnimatedSwitcher(
              duration: const Duration(milliseconds: 200),
              child: Icon(
                isActive ? activeIcon : icon,
                key: ValueKey(isActive),
                color: isActive ? AppColors.mint : AppColors.textSecondary.withValues(alpha: 0.6),
                size: 24,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              label.toUpperCase(),
              style: TextStyle(
                color: isActive ? AppColors.mint : AppColors.textSecondary.withValues(alpha: 0.6),
                fontSize: 9,
                fontWeight: isActive ? FontWeight.w700 : FontWeight.w500,
                letterSpacing: 1.0,
              ),
            ),
            const SizedBox(height: 4),
            AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              width: isActive ? 16 : 0,
              height: 2,
              decoration: BoxDecoration(
                color: isActive ? AppColors.mint : Colors.transparent,
                borderRadius: BorderRadius.circular(1),
                boxShadow: isActive
                    ? [
                        BoxShadow(
                          color: AppColors.mint.withValues(alpha: 0.5),
                          blurRadius: 6,
                        ),
                      ]
                    : [],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
