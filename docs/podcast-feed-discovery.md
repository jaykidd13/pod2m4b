# Podcast feed discovery

Feed discovery runs in GitHub Actions; Termux is not needed for discovery.

## Run it

1. Open **Actions → Discover and verify podcast feeds**.
2. Choose **Run workflow**.
3. Paste a small JSON manifest into `manifest_json`.
4. Download the `podcast-feed-discovery-report` artifact from the completed run.

Example input:

```json
{
  "shows": [
    {
      "show": "KSR",
      "episodes": [
        {
          "title": "2026-12-22 - KSR",
          "guid": "2afffb81-2679-4ca1-af2f-b5280137cd1b"
        }
      ]
    },
    {
      "show": "Another Podcast",
      "website_url": "https://publisher.example/podcast",
      "episodes": [
        {
          "title": "Exact episode title from the local download"
        }
      ]
    }
  ]
}
```

For each show, the workflow searches Apple's public podcast catalog and, when `website_url` is supplied, checks that publisher site for standard RSS/Atom autodiscovery links. It fetches the resulting feeds and reports exact episode matches. It prefers GUID, then enclosure URL, then a unique exact title. Each feed is fetched once per process and reused for all supplied episodes. This deliberately starts with two complementary discovery sources rather than scraping many overlapping directories for every show.

## Reading the report

- `VERIFIED`: every supplied episode matched a dated RSS item using an exact identity rule.
- `PARTIAL_MATCH`: at least one episode matched, but one or more supplied episodes remain unmatched. The report lists `verified_episode_count`, `total_episode_count`, and `unmatched_episodes`.
- `NO_MATCH`: candidate feeds were checked, but none of the supplied episodes matched.
- `LOOKUP_ERROR`: no candidate feed could be discovered because discovery failed.
- `NO_CANDIDATE_FEEDS`: discovery completed but returned no candidate feeds.

Each candidate also reports its own matched and unmatched episodes. A partial show-level match is never presented as fully verified.

The workflow does not edit the production catalog. After human review, add the approved show-to-feed mapping to `data/verified_show_feeds.json`. Unknown and ambiguous episodes remain held by the production resolver.

## Privacy

Only the JSON manifest is sent to GitHub. GitHub retains workflow inputs with the run history. Include only show names and the minimum episode title/GUID/enclosure information needed to verify the feed. Never include audio, M4B files, local file paths, personal notes, or a full listening-history export.
