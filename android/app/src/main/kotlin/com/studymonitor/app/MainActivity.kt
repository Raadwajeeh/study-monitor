package com.studymonitor.app

import android.os.Bundle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.appcompat.app.AppCompatActivity
import com.studymonitor.app.ui.StudyMonitorApp

class MainActivity : AppCompatActivity() {
    private val model: AppModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { StudyMonitorApp(model) }
    }

    override fun onStart() {
        super.onStart()
        (model.page.value as? Page.Session)?.session?.setForeground(true)
        model.refresh()
    }

    override fun onStop() {
        (model.page.value as? Page.Session)?.session?.setForeground(false)
        model.lockParent()
        super.onStop()
    }
}
