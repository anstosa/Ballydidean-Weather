package farm.ballydidean.weather.wear

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.AppScaffold
import androidx.wear.compose.material3.IconButton
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.TextButton

private val watchBackground = Color(0xFF151116)
private val watchInk = Color(0xFFF8DEE5)

// use a native round-screen list with shared touch and rotary scroll state
@Composable
fun WearForecastScreen(presentation: WearPresentation, changeUnit: () -> Unit) {
    val listState = rememberTransformingLazyColumnState()
    var showAbout by rememberSaveable { mutableStateOf(false) }
    // return from watch settings without closing the weather activity
    BackHandler(enabled = showAbout) { showAbout = false }
    MaterialTheme {
        AppScaffold {
            // keep settings and required attribution off the forecast list
            if (showAbout) {
                WearAboutScreen(presentation, changeUnit) { showAbout = false }
                return@AppScaffold
            }
            ScreenScaffold(scrollState = listState, contentPadding = PaddingValues(horizontal = 20.dp, vertical = 36.dp)) { padding ->
                TransformingLazyColumn(
                    state = listState,
                    contentPadding = padding,
                    modifier = Modifier.fillMaxSize().background(watchBackground)
                ) {
                    item(key = "heading") {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
                            Box(modifier = Modifier.fillMaxWidth()) {
                                Text("Forecast", color = watchInk, style = MaterialTheme.typography.titleMedium, modifier = Modifier.align(Alignment.Center))
                                IconButton(
                                    onClick = { showAbout = true },
                                    modifier = Modifier.align(Alignment.CenterEnd).padding(end = 4.dp).size(40.dp)
                                        .background(watchInk.copy(alpha = 0.12f), CircleShape)
                                        .semantics { contentDescription = "About Weather" }
                                ) {
                                    Text("i", color = watchInk, style = MaterialTheme.typography.titleMedium)
                                }
                            }
                            Text(presentation.status, color = watchInk, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center)
                        }
                    }
                    // render every forecast member, including explicit overnight-unavailable output
                    presentation.rows.forEach { row ->
                        item(key = row.key) { WeatherForecastRow(row) }
                    }
                    // missing or expired caches must remain a useful reachable screen
                    if (presentation.rows.isEmpty()) {
                        item(key = "unavailable") { WeatherForecastRow(presentation.tile) }
                    }
                }
            }
        }
    }
}

// retain watch-local preferences and discoverable data licensing away from the forecast
@Composable
private fun WearAboutScreen(presentation: WearPresentation, changeUnit: () -> Unit, close: () -> Unit) {
    val listState = rememberTransformingLazyColumnState()
    ScreenScaffold(scrollState = listState, contentPadding = PaddingValues(start = 20.dp, top = 36.dp, end = 20.dp, bottom = 20.dp)) { padding ->
        Column(modifier = Modifier.fillMaxSize().background(watchBackground).padding(padding)) {
            // keep navigation outside transforming list-item hit regions
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                IconButton(
                    onClick = close,
                    modifier = Modifier.padding(start = 4.dp).size(40.dp)
                        .background(watchInk.copy(alpha = 0.12f), CircleShape)
                        .semantics { contentDescription = "Back to forecast" }
                ) {
                    Text("‹", color = watchInk, style = MaterialTheme.typography.titleLarge)
                }
                Text("About Weather", color = watchInk, style = MaterialTheme.typography.titleSmall, textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
            }
            // let the final notice scroll above the lower circular edge
            TransformingLazyColumn(state = listState, contentPadding = PaddingValues(bottom = 48.dp), modifier = Modifier.fillMaxWidth().weight(1f)) {
                item(key = "units") {
                    TextButton(onClick = changeUnit, modifier = Modifier.fillMaxWidth()) {
                        Text("Units: ${presentation.unit.symbol}", color = watchInk)
                    }
                }
                // keep each notice independently scrollable within the circular screen
                listOf(
                    "Weather data by Open-Meteo",
                    "open-meteo.com",
                    "CC BY 4.0",
                    "https://creativecommons.org/licenses/by/4.0/",
                    "Forecast values are selected and summarized by Ballydidean Weather."
                ).forEachIndexed { index, notice ->
                    item(key = "attribution-$index") {
                        Text(notice, color = watchInk, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center,
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp))
                    }
                }
            }
        }
    }
}

// keep supplied artwork unmodified and announce complete weather without duplicate icon labels
@Composable
private fun WeatherForecastRow(row: WearForecastRow) {
    // enlarge compact artwork without squeezing words into an unreadable column
    val artworkSize = if (LocalConfiguration.current.screenWidthDp < 224) 80.dp else 96.dp
    // preserve overnight contrast without tinting the artwork
    val ink = if (row.overnight) Color(0xFFDAEAF5) else watchInk
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp).semantics(mergeDescendants = true) {
            contentDescription = "${row.time}, ${row.temperature}, ${row.description}, ${row.status}"
        }
    ) {
        Image(painterResource(row.artwork), contentDescription = null, contentScale = ContentScale.Fit, modifier = Modifier.size(artworkSize))
        Column(modifier = Modifier.weight(1f)) {
            Text(row.time, color = ink, style = MaterialTheme.typography.labelSmall)
            Text(row.temperature, color = ink, style = MaterialTheme.typography.titleMedium)
            Text(row.description, color = ink, style = MaterialTheme.typography.labelSmall)
        }
    }
}
