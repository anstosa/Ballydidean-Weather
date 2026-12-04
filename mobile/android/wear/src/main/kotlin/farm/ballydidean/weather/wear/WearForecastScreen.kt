package farm.ballydidean.weather.wear

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.AppScaffold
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
    MaterialTheme {
        AppScaffold {
            ScreenScaffold(scrollState = listState, contentPadding = PaddingValues(horizontal = 20.dp, vertical = 36.dp)) { padding ->
                TransformingLazyColumn(
                    state = listState,
                    contentPadding = padding,
                    modifier = Modifier.fillMaxSize().background(watchBackground)
                ) {
                    item(key = "heading") {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
                            Text("Forecast", color = watchInk, style = MaterialTheme.typography.titleMedium)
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
                    item(key = "units") {
                        TextButton(onClick = changeUnit, modifier = Modifier.fillMaxWidth()) {
                            Text("Units: ${presentation.unit.symbol}", color = watchInk)
                        }
                    }
                    item(key = "attribution") {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 16.dp)) {
                            Text("Open-Meteo · CC BY 4.0", color = watchInk, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center)
                            Text("creativecommons.org/licenses/by/4.0", color = watchInk, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center)
                        }
                    }
                }
            }
        }
    }
}

// keep supplied artwork unmodified and announce complete weather without duplicate icon labels
@Composable
private fun WeatherForecastRow(row: WearForecastRow) {
    // preserve overnight contrast without tinting the artwork
    val ink = if (row.overnight) Color(0xFFDAEAF5) else watchInk
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp).semantics(mergeDescendants = true) {
            contentDescription = "${row.time}, ${row.temperature}, ${row.description}, ${row.status}"
        }
    ) {
        Image(painterResource(row.artwork), contentDescription = null, contentScale = ContentScale.Fit, modifier = Modifier.size(48.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(row.time, color = ink, style = MaterialTheme.typography.labelSmall)
            Text(row.temperature, color = ink, style = MaterialTheme.typography.titleMedium)
            Text(row.description, color = ink, style = MaterialTheme.typography.labelSmall)
        }
    }
}
