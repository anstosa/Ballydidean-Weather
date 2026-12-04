plugins {
    id("com.android.library")
}

android {
    namespace = "farm.ballydidean.weather.forecast.core"
    compileSdk {
        version = release(37) {
            minorApiLevel = 0
        }
    }
    buildToolsVersion = "36.0.0"

    defaultConfig {
        minSdk = 26
    }

    sourceSets {
        getByName("test").resources.srcDir("../../shared")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
}
