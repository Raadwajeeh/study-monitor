package com.studymonitor.app.ui

import androidx.activity.compose.BackHandler
import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.studymonitor.app.AppModel
import com.studymonitor.app.HomeData
import com.studymonitor.app.Page
import com.studymonitor.app.R

private enum class Tab(@param:StringRes val label: Int, @param:DrawableRes val icon: Int) {
    TODAY(R.string.nav_today, R.drawable.ic_house),
    REPORTS(R.string.nav_reports, R.drawable.ic_chart_column),
    PARENT(R.string.nav_parent, R.drawable.ic_shield_check),
    SETTINGS(R.string.nav_settings, R.drawable.ic_settings),
}

@Composable
fun StudyMonitorApp(model: AppModel) {
    val theme by model.theme.collectAsStateWithLifecycle()
    val page by model.page.collectAsStateWithLifecycle()
    val home by model.home.collectAsStateWithLifecycle()
    val recoveryCode by model.recoveryCode.collectAsStateWithLifecycle()

    StudyTheme(theme) {
        Box(Modifier.fillMaxSize().background(palette.ground)) {
            val data = home
            when (val current = page) {
                Page.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                Page.Setup -> SetupScreen(model)
                Page.Home -> if (data != null) HomeShell(model, data)
                is Page.Session -> if (data != null) SessionScreen(model, current.session, data)
                is Page.Done -> if (data != null) DoneScreen(model, current.sessionId, data)
                is Page.Report -> if (data != null) ReportScreen(model, current.record, data)
            }
        }
        recoveryCode?.let { RecoveryCodeDialog(it, model::recoveryCodeWritten) }
    }
}

@Composable
private fun HomeShell(model: AppModel, data: HomeData) {
    var tab by rememberSaveable { mutableStateOf(Tab.TODAY) }
    BackHandler(tab != Tab.TODAY) { tab = Tab.TODAY }
    val wide = LocalConfiguration.current.screenWidthDp >= 600
    val content = @Composable {
        when (tab) {
            Tab.TODAY -> TodayScreen(model, data)
            Tab.REPORTS -> ReportsScreen(model, data)
            Tab.PARENT -> {
                ParentScreen(model, data)
                DisposableEffect(Unit) { onDispose(model::lockParent) }
            }
            Tab.SETTINGS -> SettingsScreen(model, data)
        }
    }
    if (wide) {
        Row(Modifier.fillMaxSize().safeDrawingPadding()) {
            NavigationRail(containerColor = palette.bar) {
                for (item in Tab.entries) {
                    NavigationRailItem(
                        selected = tab == item, onClick = { tab = item },
                        icon = { Icon(painterResource(item.icon), null) }, label = { Text(stringResource(item.label)) },
                    )
                }
            }
            Box(Modifier.weight(1f)) { content() }
        }
    } else {
        Scaffold(
            containerColor = palette.ground,
            bottomBar = {
                NavigationBar(containerColor = palette.bar) {
                    for (item in Tab.entries) {
                        NavigationBarItem(
                            selected = tab == item, onClick = { tab = item },
                            icon = { Icon(painterResource(item.icon), null) }, label = { Text(stringResource(item.label)) },
                        )
                    }
                }
            },
        ) { padding -> Box(Modifier.padding(padding)) { content() } }
    }
}

@Composable
private fun RecoveryCodeDialog(code: String, onWritten: () -> Unit) {
    AlertDialog(
        onDismissRequest = {},
        properties = DialogProperties(dismissOnBackPress = false, dismissOnClickOutside = false),
        title = { Text(stringResource(R.string.recovery_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
                Text(stringResource(R.string.recovery_hint), style = MaterialTheme.typography.bodyMedium)
                SelectionContainer { LeftToRight { Text(code, style = MaterialTheme.typography.titleMedium) } }
            }
        },
        confirmButton = { LinkButton(stringResource(R.string.recovery_written), onWritten) },
    )
}
