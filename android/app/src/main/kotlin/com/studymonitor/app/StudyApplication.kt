package com.studymonitor.app

import android.app.Application

class StudyApplication : Application() {
    val store by lazy { StudyStore(this) }
}
