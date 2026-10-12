"use client";
import React from "react";
import { motion, AnimatePresence } from "motion/react";
import { cn } from "@/lib/utils";

/* This project has no shadcn card primitive; the card is the same bordered surface inline. */
const Card = ({ className, children }: { className?: string; children: React.ReactNode }) => <div className={cn("rounded-xl border border-border bg-card text-card-foreground", className)}>{children}</div>;
const CardHeader = ({ children }: { children: React.ReactNode }) => <div className="px-4 pt-4 pb-2">{children}</div>;
const CardTitle = ({ className, children }: { className?: string; children: React.ReactNode }) => <h3 className={className}>{children}</h3>;
const CardContent = ({ className, children }: { className?: string; children: React.ReactNode }) => <div className={className}>{children}</div>;

/* Dashboard activity feed (21st.dev, @uniquesonu/dashboard-activities), kept to its structure: a card with a divided
 * list, each row an icon on a soft tile, a bold message and a muted line, with Framer Motion entry/exit. Generalised
 * so the second line and a trailing block can be any node, which is what the Why now feed needs. */

type IconType = React.ElementType | React.FunctionComponent<React.SVGProps<SVGSVGElement>>;

export interface ActivityItem {
  id: string;
  icon: IconType;
  message: React.ReactNode;
  /** The second line: a time, a source, or any short node. */
  timestamp?: React.ReactNode;
  /** Optional block under the two lines (a stat strip, a quote). */
  detail?: React.ReactNode;
  iconColorClass?: string;
  href?: string | null;
}

export interface RecentActivityFeedProps {
  activities: ActivityItem[];
  cardTitle?: React.ReactNode;
  emptyText?: string;
  className?: string;
}

export const RecentActivityFeed: React.FC<RecentActivityFeedProps> = ({ activities, cardTitle = "Recent Activity", emptyText = "No recent activity to display.", className }) => {
  const itemVariants = {
    hidden: { opacity: 0, y: 10 },
    visible: { opacity: 1, y: 0, transition: { duration: 0.3, ease: "easeOut" as const } },
    exit: { opacity: 0, x: -20, transition: { duration: 0.2, ease: "easeIn" as const } },
  };
  return (
    <Card className={cn("h-full", className)}>
      {cardTitle ? (
        <CardHeader>
          <CardTitle className="text-xl font-semibold text-foreground">{cardTitle}</CardTitle>
        </CardHeader>
      ) : null}
      <CardContent className="p-0">
        {activities.length === 0 ? (
          <div className="p-6 text-center text-sm text-muted-foreground">{emptyText}</div>
        ) : (
          <motion.div layout className="divide-y divide-border">
            <AnimatePresence initial={false}>
              {activities.map((activity) => (
                <motion.div key={activity.id} variants={itemVariants} initial="hidden" animate="visible" exit="exit" layout
                  className="flex items-start gap-3 p-4 transition-colors duration-200 hover:bg-muted/30">
                  <div className={cn("flex-shrink-0 rounded-full p-1.5", activity.iconColorClass || "bg-muted text-muted-foreground")}>
                    <activity.icon className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div className="flex min-w-0 flex-grow flex-col">
                    <p className="text-sm font-medium leading-tight text-foreground">{activity.message}</p>
                    {activity.timestamp ? <p className="mt-0.5 text-xs text-muted-foreground">{activity.timestamp}</p> : null}
                    {activity.detail ? <div className="mt-2">{activity.detail}</div> : null}
                  </div>
                </motion.div>
              ))}
            </AnimatePresence>
          </motion.div>
        )}
      </CardContent>
    </Card>
  );
};

export default RecentActivityFeed;
